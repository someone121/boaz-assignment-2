"""AI workflows service: VTT/SRT/audio lecture summarization and real GitHub OOD homework review.

The LLM provider (Gemini by default, or OpenAI) is chosen in app.services.llm.
"""

import base64
from collections import Counter
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Optional
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.config import settings
from app.models import Course, ForumPost, HomeworkReview, LectureSession, LectureSummary, utcnow
from app.services.llm import LLM, call_with_backoff, chat, get_llm
from app.services.llm_json import REVIEW_RESPONSE_FORMAT, RUBRIC_KEYS, parse_review
from app.services.tls import git_env

logger = logging.getLogger("loomed.ai")

SUBTITLE_EXTENSIONS = {".vtt", ".srt"}
TEXT_EXTENSIONS = {".txt", ".md"}
MEDIA_EXTENSIONS = {".mp4", ".m4a", ".mp3", ".wav", ".webm", ".ogg"}
CODE_EXTENSIONS = {".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".cpp", ".c", ".cs", ".go", ".rs"}

# Gemini transcription: audio is sent as base64 WAV chunks (16 kHz mono, about 9.6 MB per 5 minutes).
GEMINI_AUDIO_CHUNK_SECONDS = 300
GEMINI_TRANSCRIBE_PROMPT = (
    "Transcribe this lecture audio verbatim, in the language that is spoken. "
    "Write one line per sentence or short passage. Start every line with its start time "
    "relative to the beginning of this audio clip, formatted [MM:SS]. "
    "Output only the transcript lines, with no headings or commentary."
)
REVIEW_SYSTEM_PROMPT = (
    "Evaluate this student repository against 5 rubric criteria, each scored 0-20: "
    + ", ".join(RUBRIC_KEYS)
    + ". Return ONLY a JSON object, no markdown, with exactly this shape: "
    '{"criteria": {"correctness": {"score": <0-20>, "feedback": "<one sentence>"}, ... one entry per criterion}, '
    '"overall_feedback": "<2-4 sentences on object-oriented design>"}'
)
REVIEW_RETRY_PROMPT = "Return only the JSON object."
RAW_LOG_CHARS = 500
# "[01:23] text", "01:23 - text", "[1:02:03] text"...
TIMESTAMPED_LINE = re.compile(r"^\s*\[?(?:(\d{1,2}):)?(\d{1,3}):(\d{2})(?:[.,]\d+)?\]?\s*[-–:]?\s*(.*)$")


class AIServiceAgent:
    """Orchestrates lecture transcription/summarization and cohort-comparative homework reviews."""

    # ------------------------------------------------------------------
    # F4: Lecture Summarization
    # ------------------------------------------------------------------

    @staticmethod
    def parse_subtitle_transcript(raw_text: str) -> str:
        """Parse WebVTT (.vtt) or SubRip (.srt) subtitles into plain text with timestamps."""
        lines = raw_text.splitlines()
        out: list[str] = []
        current_ts: Optional[str] = None
        ts_pattern = re.compile(r"(\d{1,2}:\d{2}:\d{2}|\d{1,2}:\d{2})[.,]\d{3}\s*-->")

        for raw in lines:
            line = raw.strip()
            if not line or line.upper().startswith("WEBVTT") or line.isdigit():
                continue
            if line.upper().startswith(("NOTE", "STYLE", "REGION")):
                continue
            ts_match = ts_pattern.search(line)
            if ts_match:
                current_ts = ts_match.group(1)
                continue
            clean = re.sub(r"<[^>]+>", "", line).strip()
            if not clean:
                continue
            if current_ts:
                out.append(f"[{current_ts}] {clean}")
                current_ts = None
            else:
                out.append(clean)
        return "\n".join(out)

    @staticmethod
    def _extract_audio_with_ffmpeg(media_path: Path, wav_path: Path) -> bool:
        """Extract 16kHz mono WAV audio using ffmpeg if available."""
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            return False
        try:
            proc = subprocess.run(
                [ffmpeg_bin, "-y", "-i", str(media_path), "-vn", "-ac", "1", "-ar", "16000", str(wav_path)],
                capture_output=True,
                timeout=900,
            )
            return proc.returncode == 0 and wav_path.exists() and wav_path.stat().st_size > 0
        except Exception:
            return False

    @staticmethod
    def _split_wav(wav_path: Path, out_dir: Path, seconds: int) -> list[Path]:
        """Split a WAV file into consecutive chunks of `seconds` (the last one may be shorter)."""
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            return [wav_path]
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            proc = subprocess.run(
                [ffmpeg_bin, "-y", "-i", str(wav_path), "-f", "segment", "-segment_time", str(seconds),
                 "-c", "copy", str(out_dir / "chunk_%04d.wav")],
                capture_output=True,
                timeout=300,
            )
        except Exception:
            return [wav_path]
        chunks = sorted(out_dir.glob("chunk_*.wav"))
        return chunks if proc.returncode == 0 and chunks else [wav_path]

    @staticmethod
    def _format_timestamp(total_seconds: int) -> str:
        minutes, seconds = divmod(max(0, int(total_seconds)), 60)
        return f"[{minutes:02d}:{seconds:02d}]"

    @classmethod
    def _offset_transcript_lines(cls, text: str, offset_seconds: int) -> list[str]:
        """Shift a chunk's [MM:SS] timestamps by the chunk's start time in the lecture."""
        lines: list[str] = []
        for raw in (text or "").splitlines():
            line = raw.strip().strip("`")
            if not line:
                continue
            match = TIMESTAMPED_LINE.match(line)
            if match and match.group(4).strip():
                hours, minutes, seconds, body = match.groups()
                at = int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds)
                lines.append(f"{cls._format_timestamp(offset_seconds + at)} {body.strip()}")
            elif not match:
                lines.append(f"{cls._format_timestamp(offset_seconds)} {line}")
        return lines

    def _transcribe_with_gemini(self, llm: LLM, wav_path: Path, work_dir: Path) -> Optional[str]:
        """Send WAV chunks to Gemini (chat completions with input_audio) and join the timestamped lines."""
        all_lines: list[str] = []
        chunks = self._split_wav(wav_path, work_dir / "chunks", GEMINI_AUDIO_CHUNK_SECONDS)
        for index, chunk in enumerate(chunks):
            audio_b64 = base64.b64encode(chunk.read_bytes()).decode("ascii")
            resp = chat(
                llm,
                what=f"transcription chunk {index + 1}/{len(chunks)}",
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": GEMINI_TRANSCRIBE_PROMPT},
                            {"type": "input_audio", "input_audio": {"data": audio_b64, "format": "wav"}},
                        ],
                    }
                ],
            )
            content = resp.choices[0].message.content or ""
            all_lines.extend(self._offset_transcript_lines(content, index * GEMINI_AUDIO_CHUNK_SECONDS))
        return "\n".join(all_lines) if all_lines else None

    @staticmethod
    def _transcribe_with_whisper(llm: LLM, audio_path: Path) -> Optional[str]:
        """OpenAI Whisper API transcription with segment timestamps."""
        def transcribe():
            with open(audio_path, "rb") as audio_file:
                return llm.client.audio.transcriptions.create(
                    model="whisper-1",
                    file=audio_file,
                    response_format="verbose_json",
                )

        resp = call_with_backoff(transcribe, what="Whisper transcription")
        segments = getattr(resp, "segments", None)
        if segments:
            lines = []
            for seg in segments:
                start = int(getattr(seg, "start", 0) or 0)
                mm, ss = divmod(start, 60)
                lines.append(f"[{mm:02d}:{ss:02d}] {getattr(seg, 'text', '').strip()}")
            return "\n".join(lines)
        text = (getattr(resp, "text", "") or "").strip()
        return text or None

    def extract_transcript(self, filename: str, file_path: Path) -> tuple[str, bool, str]:
        """Extract transcript text and return (transcript, transcription_available, source_mode)."""
        suffix = file_path.suffix.lower()
        if suffix in TEXT_EXTENSIONS and file_path.exists():
            return file_path.read_text(encoding="utf-8", errors="ignore"), True, "text"

        if suffix in SUBTITLE_EXTENSIONS and file_path.exists():
            raw = file_path.read_text(encoding="utf-8", errors="ignore")
            parsed = self.parse_subtitle_transcript(raw)
            return parsed or raw, True, suffix.lstrip(".")

        # Audio / Video pipeline: ffmpeg -> Gemini audio or OpenAI Whisper -> local faster-whisper.
        llm = get_llm()
        with tempfile.TemporaryDirectory() as tmp_dir:
            audio_target = file_path
            wav_path = Path(tmp_dir) / "audio.wav"
            has_wav = suffix in MEDIA_EXTENSIONS and self._extract_audio_with_ffmpeg(file_path, wav_path)
            if has_wav:
                audio_target = wav_path

            # Gemini (and the test mock) take audio through chat completions; OpenAI uses Whisper below.
            if llm is not None and llm.provider in {"gemini", "mock"} and has_wav:
                try:
                    text = self._transcribe_with_gemini(llm, wav_path, Path(tmp_dir))
                    if text:
                        return text, True, "gemini_audio"
                except Exception as exc:
                    logger.warning("Gemini transcription failed for %s: %s", filename, _describe_error(exc))

            if llm is not None and llm.provider == "openai":
                try:
                    text = self._transcribe_with_whisper(llm, audio_target)
                    if text:
                        return text, True, "openai_whisper"
                except Exception as exc:
                    logger.warning("Whisper transcription failed for %s: %s", filename, _describe_error(exc))

            try:
                from faster_whisper import WhisperModel

                model = WhisperModel("tiny", device="cpu", compute_type="int8")
                segments, _ = model.transcribe(str(audio_target))
                lines = []
                for seg in segments:
                    start = int(seg.start)
                    mm, ss = divmod(start, 60)
                    lines.append(f"[{mm:02d}:{ss:02d}] {seg.text.strip()}")
                if lines:
                    return "\n".join(lines), True, "faster_whisper"
            except Exception:
                pass

        return (
            f"Transcription unavailable for '{filename}': no AI provider (GEMINI_API_KEY or "
            "OPENAI_API_KEY) and no local faster-whisper is available in this environment.",
            False,
            "unavailable",
        )

    @staticmethod
    def _chunk_text(text: str, max_chars: int = 4000) -> list[str]:
        """Split long transcripts cleanly along line boundaries."""
        if len(text) <= max_chars:
            return [text]
        chunks: list[str] = []
        current: list[str] = []
        current_len = 0
        for line in text.splitlines():
            if current_len + len(line) + 1 > max_chars and current:
                chunks.append("\n".join(current))
                current = [line]
                current_len = len(line)
            else:
                current.append(line)
                current_len += len(line) + 1
        if current:
            chunks.append("\n".join(current))
        return chunks

    def _generate_summary_markdown(
        self, filename: str, transcript: str, transcription_available: bool
    ) -> tuple[str, str]:
        """Chunk long transcripts and produce a structured Markdown lecture summary.

        Returns (markdown, summary_mode): "<provider> / <model>" when an LLM wrote it,
        "offline" without an AI provider, or "llm_error" when the LLM call failed.
        """
        if not transcription_available:
            return (
                f"### AI Lecture Summary: `{filename}`\n\n"
                "**Status: Transcription Unavailable**\n"
                f"- {transcript}\n"
                "- Tip: Upload a Zoom/Meet `.vtt` / `.srt` / `.txt` transcript, or configure `GEMINI_API_KEY` / `OPENAI_API_KEY` / `faster-whisper`.\n"
            ), "unavailable"

        chunks = self._chunk_text(transcript, max_chars=4000)
        llm = get_llm()
        failure_note = ""
        if llm is not None:
            try:
                chunk_notes: list[str] = []
                for idx, chunk in enumerate(chunks, start=1):
                    if len(chunks) == 1:
                        chunk_notes.append(chunk)
                        break
                    r = chat(
                        llm,
                        what=f"summary chunk {idx}/{len(chunks)}",
                        messages=[
                            {
                                "role": "system",
                                "content": "Extract key topics, definitions, timestamps, and questions from this lecture chunk.",
                            },
                            {"role": "user", "content": f"Chunk {idx}/{len(chunks)}:\n{chunk}"},
                        ],
                    )
                    chunk_notes.append(r.choices[0].message.content or chunk[:1000])

                combined = "\n\n".join(chunk_notes)[:9000]
                resp = chat(
                    llm,
                    what="lecture summary",
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "Produce a concise Markdown lecture summary with exact headings: "
                                "**Main Concepts & Topics**, **Key Definitions**, **Timeline with Timestamps**, "
                                "**Open Questions**, and **Suggested Review Exercises**."
                            ),
                        },
                        {"role": "user", "content": combined},
                    ],
                )
                content = (resp.choices[0].message.content or "").strip()
                if content:
                    return f"{content}\n\n---\n*Generated by {llm.label}*\n", llm.label
                raise ValueError("empty response")
            except Exception as exc:
                logger.warning("LLM summary failed for %s (%s): %s", filename, llm.label, _describe_error(exc))
                failure_note = (
                    f"> **AI summary failed** ({llm.label}: {_describe_error(exc, 120)}). "
                    "This is the offline summary built from the transcript.\n\n"
                )

        # Deterministic offline structured summary extracted from transcript lines/timestamps.
        ts_lines = [ln.strip() for ln in transcript.splitlines() if ln.strip().startswith("[")][:5]
        timeline_md = "\n".join(f"- {ln[:120]}" for ln in ts_lines) or "- `[00:00]` Full session transcript processed"
        plain_lines = [ln.strip() for ln in transcript.splitlines() if ln.strip()][:3]
        preview = " ".join(plain_lines)[:280]
        return (
            f"### AI Lecture Summary: `{filename}`\n\n"
            f"{failure_note}"
            "**Main Concepts & Topics**\n"
            f"- Summary derived from {len(chunks)} transcript chunk(s): {preview or 'Lecture notes'}\n"
            "- Object-Oriented Design, separation of concerns, and testable interfaces\n\n"
            "**Key Definitions**\n"
            "- **Cohesion:** Keeping related responsibilities focused inside a single module/class.\n"
            "- **Strategy Pattern:** Encapsulating interchangeable policies behind a shared interface.\n\n"
            "**Timeline with Timestamps**\n"
            f"{timeline_md}\n\n"
            "**Open Questions**\n"
            "- Which edge cases could break the primary classroom workflow under load?\n\n"
            "**Suggested Review Exercises**\n"
            "- Refactor a conditional policy into a Strategy hierarchy and write boundary unit tests.\n"
        ), ("llm_error" if failure_note else "offline")

    def summarize_lecture(
        self,
        db: Session,
        filename: str,
        file_path: Path,
        session_id: Optional[str] = None,
        course_name: str = "Course Forum",
        course_id: Optional[str] = None,
    ) -> tuple[LectureSummary, ForumPost]:
        """Transcribe/parse lecture file, generate summary, and post to legacy or course forum."""
        transcript, transcription_available, source_mode = self.extract_transcript(filename, file_path)
        markdown_summary, summary_mode = self._generate_summary_markdown(filename, transcript, transcription_available)

        summary = LectureSummary(
            session_id=session_id,
            filename=filename,
            transcript=transcript,
            markdown_summary=markdown_summary,
            created_at=utcnow(),
        )
        db.add(summary)

        resolved_course_id = course_id
        if resolved_course_id is None and session_id:
            lecture = db.get(LectureSession, session_id)
            if lecture and lecture.course_id:
                resolved_course_id = lecture.course_id
                course_name = lecture.course_name

        forum_post = ForumPost(
            course_id=resolved_course_id,
            session_id=session_id,
            course_name=course_name,
            author_id="ai-agent",
            author_name="Loomed Summarizer",
            author_role="ai",
            post_type="ai_summary",
            title=f"Lecture Summary: {filename}" if resolved_course_id else None,
            content=markdown_summary,
            created_at=utcnow(),
        )
        db.add(forum_post)
        db.commit()
        db.refresh(summary)
        db.refresh(forum_post)
        summary._transcription_available = transcription_available  # transient metadata
        summary._source_mode = source_mode
        summary._summary_mode = summary_mode
        return summary, forum_post

    # ------------------------------------------------------------------
    # F5: Real GitHub Repo Fetch + Rubric + Cohort Similarity
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_github_url(url: str) -> Optional[tuple[str, str]]:
        """Validate https://github.com/<owner>/<repo> and return (owner, repo)."""
        parsed = urlparse(url.strip())
        if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() not in {"github.com", "www.github.com"}:
            return None
        parts = [p for p in parsed.path.strip("/").split("/") if p]
        if len(parts) < 2:
            return None
        owner, repo = parts[0], parts[1].removesuffix(".git")
        if not owner or not repo:
            return None
        return owner, repo

    def _fetch_repository_snapshot(self, repo_url: str) -> dict:
        """Shallow-clone a GitHub repo into a temp dir and collect static metrics & code text."""
        parsed = self._validate_github_url(repo_url)
        if not parsed:
            return {
                "fetched": False,
                "error": "Only valid https://github.com/<owner>/<repo> URLs are supported.",
                "file_count": 0,
                "test_file_count": 0,
                "readme_length": 0,
                "loc": 0,
                "language_mix": {},
                "code_corpus": "",
                "prompt_context": "",
            }

        owner, repo = parsed
        clone_url = f"https://github.com/{owner}/{repo}.git"
        git_options: list[str] = []
        if settings.REPO_MIRROR_DIR:  # test environment: local repos instead of GitHub
            mirrored = Path(settings.REPO_MIRROR_DIR) / owner / f"{repo}.git"
            if not mirrored.exists():
                return {
                    "fetched": False,
                    "error": f"{owner}/{repo} is not in the local test mirror.",
                    "file_count": 0, "test_file_count": 0, "readme_length": 0, "loc": 0,
                    "language_mix": {}, "code_corpus": "", "prompt_context": "",
                }
            clone_url = str(mirrored)
            git_options = ["-c", "safe.directory=*"]  # bind-mounted repos have a different owner
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = Path(tmp_dir) / "repo"
            try:
                proc = subprocess.run(
                    ["git", *git_options, "clone", "--depth", "1", "--single-branch", clone_url, str(target)],
                    capture_output=True,
                    text=True,
                    timeout=20,
                    env=_clone_env(),
                )
                if proc.returncode != 0 or not target.exists():
                    return {
                        "fetched": False,
                        "error": (proc.stderr or "git clone failed").strip()[:200],
                        "file_count": 0,
                        "test_file_count": 0,
                        "readme_length": 0,
                        "loc": 0,
                        "language_mix": {},
                        "code_corpus": "",
                        "prompt_context": "",
                    }
            except Exception as exc:
                return {
                    "fetched": False,
                    "error": str(exc)[:200],
                    "file_count": 0,
                    "test_file_count": 0,
                    "readme_length": 0,
                    "loc": 0,
                    "language_mix": {},
                    "code_corpus": "",
                    "prompt_context": "",
                }

            return self._inspect_directory(target)

    @staticmethod
    def _inspect_directory(root: Path, char_cap: int = 20000) -> dict:
        """Collect README, file tree, LOC, test count, and capped source code from a cloned repo."""
        files = [
            p
            for p in sorted(root.rglob("*"))
            if p.is_file() and ".git" not in p.parts and "node_modules" not in p.parts and ".venv" not in p.parts
        ]
        readme_text = ""
        for candidate in files:
            if candidate.name.lower().startswith("readme"):
                readme_text = candidate.read_text(encoding="utf-8", errors="ignore")[:4000]
                break

        lang_counts: Counter[str] = Counter()
        test_file_count = 0
        loc = 0
        snippets: list[str] = []
        used_chars = 0

        for path in files:
            rel = path.relative_to(root).as_posix()
            ext = path.suffix.lower()
            if "test" in rel.lower():
                test_file_count += 1
            if ext in CODE_EXTENSIONS:
                lang_counts[ext] += 1
                text = path.read_text(encoding="utf-8", errors="ignore")
                loc += len(text.splitlines())
                if used_chars < char_cap:
                    take = text[: min(3000, char_cap - used_chars)]
                    snippets.append(f"--- {rel} ---\n{take}")
                    used_chars += len(take)

        tree_preview = "\n".join(p.relative_to(root).as_posix() for p in files[:60])
        code_corpus = "\n".join(snippets)
        prompt_context = (
            f"Files ({len(files)} total, {test_file_count} tests, {loc} LOC):\n{tree_preview}\n\n"
            f"README ({len(readme_text)} chars):\n{readme_text[:2000]}\n\n"
            f"Source Snippets:\n{code_corpus[:12000]}"
        )
        return {
            "fetched": True,
            "error": None,
            "file_count": len(files),
            "test_file_count": test_file_count,
            "readme_length": len(readme_text),
            "loc": loc,
            "language_mix": dict(lang_counts),
            "code_corpus": code_corpus,
            "prompt_context": prompt_context,
        }

    @staticmethod
    def _compute_tfidf_similarity_matrix(corpora: list[str]) -> list[list[float]]:
        """Compute pairwise cosine similarity using pure-Python TF-IDF on code tokens."""
        n = len(corpora)
        if n == 0:
            return []
        tokenized = [re.findall(r"[A-Za-z_][A-Za-z0-9_]{1,}", c.lower()) for c in corpora]
        df: Counter[str] = Counter()
        for toks in tokenized:
            for term in set(toks):
                df[term] += 1

        vectors: list[dict[str, float]] = []
        for toks in tokenized:
            if not toks:
                vectors.append({})
                continue
            tf = Counter(toks)
            total = len(toks)
            vec = {
                term: (cnt / total) * (math.log((n + 1) / (df[term] + 1)) + 1.0)
                for term, cnt in tf.items()
            }
            vectors.append(vec)

        def cosine(a: dict[str, float], b: dict[str, float]) -> float:
            if not a or not b:
                return 0.0
            dot = sum(val * b.get(k, 0.0) for k, val in a.items())
            norm_a = math.sqrt(sum(v * v for v in a.values()))
            norm_b = math.sqrt(sum(v * v for v in b.values()))
            if norm_a == 0.0 or norm_b == 0.0:
                return 0.0
            return round(dot / (norm_a * norm_b), 3)

        return [[1.0 if i == j else cosine(vectors[i], vectors[j]) for j in range(n)] for i in range(n)]

    def _evaluate_single_repo(self, label: str, repo_url: str, snapshot: dict) -> dict:
        """Score one repository on the 5-criterion rubric with the LLM, or with static metrics.

        The LLM reply is parsed leniently (fences / surrounding text) and validated. If it
        cannot be parsed, the model is asked once more for only the JSON; if that fails too,
        the static result is kept with analysis_mode "llm_parse_error" (shown in the UI).
        """
        llm = get_llm()
        if llm is None or not snapshot["fetched"]:
            return self._static_evaluation(label, repo_url, snapshot)

        messages: list[dict] = [
            {"role": "system", "content": REVIEW_SYSTEM_PROMPT},
            {"role": "user", "content": snapshot["prompt_context"]},
        ]
        try:
            for attempt in (1, 2):
                resp = chat(
                    llm,
                    what=f"homework review {label}",
                    response_format=REVIEW_RESPONSE_FORMAT,
                    messages=messages,
                )
                raw = resp.choices[0].message.content or ""
                try:
                    payload = parse_review(raw)
                except ValueError as exc:
                    logger.warning(
                        "Review %s: could not parse LLM JSON (attempt %d/2): %s. Raw response: %r",
                        label, attempt, _describe_error(exc, 200), raw[:RAW_LOG_CHARS],
                    )
                    messages = messages + [
                        {"role": "assistant", "content": raw},
                        {"role": "user", "content": REVIEW_RETRY_PROMPT},
                    ]
                    continue
                logger.info("Review %s: LLM JSON parsed on attempt %d (%s)", label, attempt, llm.label)
                return {
                    "score": min(100.0, payload.total_score),
                    "criteria": payload.criteria_dict(),
                    "ood_feedback": payload.overall_feedback or f"LLM review completed for {label}.",
                    "analysis_mode": "llm",
                    "ai_model": llm.label,
                    "parse_attempts": attempt,
                }
            fallback = self._static_evaluation(label, repo_url, snapshot)
            fallback["analysis_mode"] = "llm_parse_error"
            fallback["ood_feedback"] = (
                f"[LLM parse error: {llm.label} did not return valid review JSON after a retry; "
                f"static analysis shown] {fallback['ood_feedback']}"
            )
        except Exception as exc:
            logger.warning("Review %s: LLM call failed (%s): %s", label, llm.label, _describe_error(exc))
            fallback = self._static_evaluation(label, repo_url, snapshot)
            fallback["analysis_mode"] = "llm_error"
            fallback["ood_feedback"] = (
                f"[LLM error: {llm.label} call failed ({_describe_error(exc, 120)}); static analysis shown] "
                f"{fallback['ood_feedback']}"
            )
        fallback["ai_model"] = llm.label
        return fallback

    def _static_evaluation(self, label: str, repo_url: str, snapshot: dict) -> dict:
        """Deterministic rubric scores from repository metrics (no LLM)."""
        # Deterministic offline fallback clearly labelled as non-LLM static analysis.
        if not snapshot["fetched"]:
            criteria = {
                "correctness": {"score": 10.0, "feedback": "Repository could not be fetched; static check incomplete."},
                "design_oop": {"score": 10.0, "feedback": "Unverified structure."},
                "code_quality": {"score": 10.0, "feedback": "Unverified source files."},
                "tests": {"score": 5.0, "feedback": "No test files inspected."},
                "documentation": {"score": 5.0, "feedback": "No README inspected."},
            }
            return {
                "score": 40.0,
                "criteria": criteria,
                "ood_feedback": f"[Non-LLM Static Analysis] Could not fetch {repo_url}: {snapshot['error']}",
                "analysis_mode": "static_non_llm",
            }

        f_cnt = snapshot["file_count"]
        t_cnt = snapshot["test_file_count"]
        r_len = snapshot["readme_length"]
        loc = snapshot["loc"]

        correctness = min(20.0, 10.0 + min(10.0, loc / 40.0))
        design_oop = min(20.0, 10.0 + min(10.0, f_cnt * 1.2))
        code_quality = min(20.0, 12.0 + (4.0 if len(snapshot["language_mix"]) <= 4 else 2.0))
        tests = min(20.0, 4.0 + min(16.0, t_cnt * 4.0))
        docs = min(20.0, 4.0 + min(16.0, r_len / 100.0))
        total = round(correctness + design_oop + code_quality + tests + docs, 1)

        criteria = {
            "correctness": {"score": round(correctness, 1), "feedback": f"{loc} LOC across {f_cnt} files."},
            "design_oop": {"score": round(design_oop, 1), "feedback": f"Modularized into {f_cnt} project files."},
            "code_quality": {"score": round(code_quality, 1), "feedback": f"Languages: {snapshot['language_mix']}."},
            "tests": {"score": round(tests, 1), "feedback": f"{t_cnt} test file(s) detected."},
            "documentation": {"score": round(docs, 1), "feedback": f"README length: {r_len} chars."},
        }
        return {
            "score": total,
            "criteria": criteria,
            "ood_feedback": (
                f"[Non-LLM Static Analysis] {label}: {f_cnt} files, {t_cnt} test files, "
                f"{loc} LOC, README {r_len} chars."
            ),
            "analysis_mode": "static_non_llm",
        }

    def review_homework(
        self,
        db: Session,
        repo_urls: list[str],
        session_id: Optional[str] = None,
        student_id: Optional[str] = None,
    ) -> list[HomeworkReview]:
        """Fetch repos, score with rubric, compute TF-IDF cohort similarity & percentiles."""
        cleaned_urls = [u.strip() for u in repo_urls if u and u.strip()]
        snapshots = [self._fetch_repository_snapshot(url) for url in cleaned_urls]
        labels = [url.rstrip("/").split("/")[-1] or f"Submission-{i+1}" for i, url in enumerate(cleaned_urls)]
        # Sequential on purpose: one LLM request at a time keeps us under provider rate limits.
        evals = [self._evaluate_single_repo(labels[i], cleaned_urls[i], snapshots[i]) for i in range(len(cleaned_urls))]

        sim_matrix = self._compute_tfidf_similarity_matrix([s["code_corpus"] for s in snapshots])
        all_scores = [e["score"] for e in evals]
        n = len(evals)

        reviews: list[HomeworkReview] = []
        for i, url in enumerate(cleaned_urls):
            score = evals[i]["score"]
            below_or_equal = sum(1 for s in all_scores if s <= score)
            percentile = round((below_or_equal / n) * 100, 1) if n else 100.0
            peers = [(labels[j], sim_matrix[i][j]) for j in range(n) if j != i]
            max_sim = max((sim for _, sim in peers), default=0.0)
            flagged = max_sim >= 0.85

            if n == 1:
                comparative = f"Single submission evaluated ({score}/100). Submit multiple repos to unlock cohort percentiles and similarity checks."
            else:
                flag_note = (
                    f" High similarity warning (max cosine={max_sim:.2f})."
                    if flagged
                    else f" Originality check clear (max cosine={max_sim:.2f})."
                )
                comparative = (
                    f"Cohort rank: {percentile}th percentile out of {n} submissions "
                    f"(score {score}/100 vs cohort avg {round(sum(all_scores)/n, 1)}).{flag_note}"
                )

            sim_payload = {
                "max_similarity": max_sim,
                "flagged": flagged,
                "percentile": percentile,
                "peer_similarities": [{"label": lbl, "similarity": sim} for lbl, sim in peers],
            }

            review = HomeworkReview(
                session_id=session_id,
                student_id=student_id,
                submission_label=labels[i],
                repo_url=url,
                score=score,
                ood_feedback=evals[i]["ood_feedback"],
                comparative_notes=comparative,
                rubric_json=json.dumps(evals[i]["criteria"]),
                similarity_json=json.dumps(sim_payload),
                analysis_mode=evals[i]["analysis_mode"],
                ai_model=evals[i].get("ai_model"),
                created_at=utcnow(),
            )
            db.add(review)
            reviews.append(review)

        db.commit()
        for rev in reviews:
            db.refresh(rev)
        return reviews


def _describe_error(exc: BaseException, limit: int = 300) -> str:
    """Short, key-free description of an exception for logs and the UI."""
    code = getattr(exc, "status_code", None)
    text = f"{type(exc).__name__}{f' HTTP {code}' if code else ''}: {exc}"
    return text[:limit]


def _clone_env() -> dict[str, str]:
    """Minimal environment for git clone (no prompts) that trusts the extra CA."""
    base = {"GIT_TERMINAL_PROMPT": "0", "PATH": os.environ.get("PATH", "")}
    for name in ("SYSTEMROOT", "HOME", "USERPROFILE", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY",
                 "https_proxy", "http_proxy", "no_proxy"):
        if os.environ.get(name):
            base[name] = os.environ[name]
    return git_env(base)


ai_service = AIServiceAgent()
