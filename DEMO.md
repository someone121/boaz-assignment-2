# Loomed — 10-Minute In-Class Demo Script (`DEMO.md`)

This script walks through a live 10-minute classroom demonstration of **Loomed** covering all five core features (**F1–F5**).

---

## Security Before the First Start (once, before anything else)

The demo may be reached through a public tunnel, which puts the lecturer login on the internet. Set both of these in `.env` **before the very first start**:

```ini
SECRET_KEY=<a long random string, at least 16 characters>
DEFAULT_LECTURER_PASSWORD=<a strong password>
```

PowerShell can make a random key: `[Convert]::ToBase64String((1..32 | ForEach-Object { Get-Random -Maximum 256 }))`.

- The lecturer account is created **once**, with the password set at that moment. Changing `DEFAULT_LECTURER_PASSWORD` later does nothing for an existing account.
- `SECRET_KEY` salts the password hashes, so changing it later breaks every existing lecturer login.
- **Already started with the defaults?** Stop the app, move `data/smartclass.db` (plus its `-wal` / `-shm` files) out of `data/` as a backup, set both values, and start again. This creates a fresh database: courses, sessions and forum posts start empty.

**Start the demo with `.\start.ps1`** (or `.\start.ps1 -Tunnel` for a public Cloudflare tunnel). `-Tunnel` **refuses to start** while `SECRET_KEY` is missing, the default or shorter than 16 characters, while `DEFAULT_LECTURER_PASSWORD` is missing or `admin123`, or while the stored lecturer account still accepts `admin123`. Without `-Tunnel` the same problems only print a yellow warning, which is fine on a private classroom LAN. The server log also warns at every start while a default is in use.

---

## Pre-Class Checklist (Run 5 Minutes Before Demo)

- [ ] **Security defaults replaced** (see above) if the demo will be reachable through a tunnel.

- [ ] **AI key set and tested:** Verify `.env` has a valid `GEMINI_API_KEY` (or `AI_PROVIDER=openai` with `OPENAI_API_KEY`) for LLM summaries, reviews and audio transcription. Without a key, `.vtt`/`.srt`/`.txt` summaries and `[Non-LLM Static Analysis]` reviews work offline.
- [ ] **AI results pre-generated** (see *Pre-Class: Pre-Generate the AI Results* below). Done the day before, not 5 minutes before.
- [ ] **Phone address checked:** run `.\start.ps1` (it detects the LAN address and writes `PUBLIC_BASE_URL`). On the dashboard, **Change address → Test** says *OK*, and a test phone opens the URL printed under a QR code. See *Getting Phones Connected* below.
- [ ] **Firewall port `8000` open:** Ensure inbound TCP port `8000` is allowed on your local firewall for the classroom Wi-Fi profile.
- [ ] **Sample assets ready in `data/samples/`:**
  - Sample classroom photo (`.jpg`/`.png`) for **Count People in Class Photo**.
  - Sample `.vtt` (or `.srt`) transcript for **Lecture Summarizer**.
  - Sample `.xlsx` question bank (`Question | A | B | C | D | Correct`).
  - Text file with 2–3 public GitHub repository URLs for **Homework Review**.
- [ ] **Student phones on the same Wi-Fi:** Confirm at least one test phone can load `http://<LAN_IP>:8000/student_dashboard`.

---

## Pre-Class: Pre-Generate the AI Results (the day before)

> **Live AI calls are fast now, but not guaranteed.** With the default model `gemini-3.5-flash-lite`, a review, a summary or a minute of audio takes about 2–10 s. On the free tier, Google can still queue requests or answer HTTP 429/503 (the app retries those). Each model also has a **daily request limit**: our key hit 20 requests per day on `gemini-3.8-flash`. The demo therefore runs at most one live AI call and keeps the stored results as the fallback.

Run the lecture summary and the homework reviews **the day before** with the pre-generation script. It runs inside the app container with the app's own code and settings, so the stored results are real LLM output:

1. Start the app (`docker compose up -d`), sign in as the lecturer, and note the course ID (`GET /api/courses`, or the course picker).
2. Run, from the repo root:
   ```bash
   python promo/scripts/pregen.py --llm --container loomed --course <COURSE_ID> \
       --summary data/samples/lecture.vtt \
       --repo https://github.com/<org>/<repo-a> --repo https://github.com/<org>/<repo-b>
   ```
   It prints progress per repository and runs them one after another. Successful LLM results are cached, so a rerun resumes and skips repositories that are already done. If a repository still fails after the retries, the script stops and names it; nothing is stored for it. The script allows up to 30 minutes; with Flash-Lite it usually takes about a minute.
3. Check: the summary appears in the **Course Forum**, and **Tab 2 → Show stored reviews** lists every repository with `gemini / gemini-3.5-flash-lite` under its name. A red `llm_error` or `llm_parse_error` badge means that review did not come from the LLM; rerun step 2.

**Do not run pre-generation again on demo day.** It would spend quota that the live call needs, and the stored results are already in the database.

## Morning of the Demo: Quota Check

Make one trivial AI call to confirm that today's quota is not used up (this uses 1 request; the key is never printed):

```bash
python -c "from app.services.llm import get_llm, chat; l = get_llm(); print(l.label, '->', chat(l, messages=[{'role': 'user', 'content': 'Reply with OK'}]).choices[0].message.content)"
```

- `gemini / gemini-3.5-flash-lite -> OK` within a few seconds: good to go.
- `QuotaExhaustedError ... resets in about N h`: the daily quota is used up. Present the stored results only and skip the live call.

---

## Pre-Demo Setup (2 minutes before class)

1. **Start the server on your laptop** (from the repo folder):
   ```powershell
   .\start.ps1
   # If Windows blocks scripts ("running scripts is disabled on this system"):
   powershell -ExecutionPolicy Bypass -File .\start.ps1
   ```
   It detects your LAN address, writes `PUBLIC_BASE_URL` and `HOST_LAN_IPS` to `.env`, runs `docker compose up -d`, waits for `/api/health`, opens the lecturer dashboard, and prints the address phones use. Without Docker: `python -m uvicorn app.main:app --host 0.0.0.0 --port 8000` and set `PUBLIC_BASE_URL` yourself.
2. **Sign in on `http://localhost:8000/lecturer_dashboard`** (the webcam needs `localhost` or https): ID `111111111` (or your `DEFAULT_LECTURER_ID`) with the `DEFAULT_LECTURER_PASSWORD` you set in `.env` (`admin123` only if you kept the private-LAN default). QR codes still point phones at the LAN address shown in the **Phone address for QR codes** bar.
3. **Check the phone address** in that bar. If it shows *"Phones can't open localhost — choose a LAN address"*, open **Change address**, pick a detected address (the QR codes are redrawn at once) and press **Test**.
4. **Optional:** Seed the class roster in **Tab 4 → Import Student Roster** using a CSV/XLSX of student first names (no ID numbers needed).

---

## Getting Phones Connected

Every QR code shows its exact address underneath (with a **Copy** button). Phones must be able to reach that address.

**Normal case: laptop and phones on the same Wi-Fi.** `.\start.ps1` picks the adapter that has the default route (skipping Hyper-V/WSL/Docker/VPN adapters). If you have several networks, **Change address** lists every detected address; **Test** checks it from the laptop.

**Campus Wi-Fi with client isolation.** Many campus and guest networks (e.g. eduroam) block devices from talking to each other. Then **Test** says *OK* on the laptop, but phones time out. Use a hotspot or the tunnel instead.

**Hotspot (works without campus Wi-Fi):**
- *Phone hotspot:* turn on the hotspot on your phone, connect the laptop and the students' phones to it, then run `.\start.ps1` again. A phone hotspot usually allows about 10 devices.
- *Windows Mobile Hotspot:* Settings → Network & internet → Mobile hotspot → On (share the laptop's connection). Phones join the laptop's network, and the laptop's address there is usually `192.168.137.1`. Run `.\start.ps1` again.
- After **any** network change, re-run `.\start.ps1`: it detects the new address, updates `.env` and the QR codes. An address you chose by hand on the old network is replaced automatically.

**Public tunnel (phones on mobile data, or isolated Wi-Fi):**
1. Install cloudflared once: `winget install --id Cloudflare.cloudflared`.
2. Make sure `SECRET_KEY` and `DEFAULT_LECTURER_PASSWORD` are not defaults (see *Security Before the First Start*). Otherwise the script refuses.
3. Run `.\start.ps1 -Tunnel`. It starts a Cloudflare quick tunnel and uses its `https://….trycloudflare.com` address in the QR codes. The address changes every time. Keep the window open; **Ctrl+C** stops the tunnel and switches the QR codes back to the LAN address. Without cloudflared it warns and continues on the LAN only.

**Tell the students:** if the phone asks whether the browser may *find and connect to devices on your local network*, tap **Allow**. If a page doesn't load, check that the phone is on the same Wi-Fi or hotspot as the laptop, not on mobile data (unless you use the tunnel).

---

## Live 10-Minute Demo Flow

### Minute 0–2: F1 Visual Attendance + Student Self Check-In
1. Click **+ Start Session** (e.g., `"I2SE Live Demo"`).
2. Open **Tab 3: Attendance Control**:
   - **Class Photo Count:** Upload one of the course classroom photos in **Count People in Class Photo** → show the bounding-box overlay and detected student count.
   - **Self Check-In QR:** Click **Show Check-In QR** → students scan with their phone camera, log in with any demo ID/name, and tap **"I'm Here"** → watch their row appear live in the **Tracked Dwell-Time Roster** (`source: self_checkin`).
   - *(Optional)* Click **Start Webcam Stream** to demonstrate continuous ByteTrack dwell-time accumulation.

### Minute 2–4: F3 Instant KISS Poll
1. Switch to **Tab 1: Live Quiz & Instant Polls**.
2. Click **Quick Yes/No** (`"Do you understand the current concept?"`) and click **Broadcast Live Poll**.
3. Students tap Yes/No on their phone → watch the `Chart.js` bar chart update live via WebSocket.
4. Click **Close Poll** → show the **"Poll Closed"** badge on the student view.

### Minute 4–6: F1/F2 5-Minute Timed QR Quiz
1. Upload a sample `.xlsx` question bank in **Tab 1** (`Question | A | B | C | D | Correct`).
2. Click **Launch Next Question** → project the 5-minute QR code (`05:00` countdown).
3. Students scan, pick an answer, and submit → watch the response counter and chart update live.

### Minute 6–8: F2 Real-Time Course Forum & Private Suggestions
1. Open `/forum` (in a second tab or student phone).
2. Post a thread or reply → show it appearing live on connected clients via WebSocket (`FORUM_THREAD_NEW` / `FORUM_COMMENT_NEW`).
3. Student sends a **Private Message to Lecturer** → switch to **Tab 4 → Student Messages / Suggestions** on the Lecturer Dashboard to see it arrive live and click **Mark as Read**.

### Minute 8–9: F4 Lecture Summary
1. Open the **Course Forum** and show the pre-generated **Lecture Summary** thread: Main Concepts & Topics, Key Definitions, Timeline, Open Questions, Review Exercises, and the *Generated by gemini / gemini-3.5-flash-lite* line.

### Minute 9–10: F5 Homework Comparative Review + Spreadsheet Export
1. **The demo's one live AI call:** in **Tab 2 → AI Homework Comparative Review**, paste **one** GitHub repository URL and click **Run Comparative OOD Evaluation**. The button shows "Reviewing 1 repository…"; the result normally appears in about 10 s (clone plus review), with the 5-criterion rubric, the feedback and `gemini / gemini-3.5-flash-lite` under the name.
   - **Fallback:** if it has not returned after about 30 s, or shows a red `llm_error` badge, click **Show stored reviews** and present the pre-generated cohort.
2. Click **Show stored reviews** in any case to show the cohort view, which one repository cannot show: percentiles across submissions and the TF-IDF similarity check.
3. In **Tab 3**, click **End Session & Download CSV** and **Download .xlsx** → open the offline spreadsheet and the cozy **Session Report** modal.

---

## Fallback Plan (If Wi-Fi or Camera Fails)

| Issue | Fallback Action |
| :--- | :--- |
| **Classroom Wi-Fi blocks LAN port 8000** | Open two browser windows on the presenter laptop (`http://localhost:8000/lecturer_dashboard` and an incognito window at `http://localhost:8000/student_dashboard`), and copy-paste the QR URLs directly to demonstrate the exact same end-to-end flow. |
| **Laptop webcam unavailable / blocked** | Use **Count People in Class Photo** with a sample `.jpg` or upload a short `.mp4` clip via **Choose Frame / Video → Process**. |
| **Live AI call slow or failing (429 / quota / 503)** | Show the stored results: the pre-generated summary in the Course Forum and **Show stored reviews** in Tab 2. Do not retry repeatedly in front of the class. A failed live call is shown, never hidden: the summary starts with "AI summary failed", and a review gets a red `llm_error` badge. |
| **No AI key or internet** | Lecture summary works offline with `.vtt`/`.srt`/`.txt` transcripts, and Homework Review automatically switches to `[Non-LLM Static Analysis]` + local TF-IDF similarity. |
| **Student device goes offline** | Posting a forum thread/reply or private message queues it in `localStorage` with a `Queued (offline)` badge and flushes automatically when back online. |
