/**
 * Axios API wrapper and interceptors for Loomed.
 */

const apiClient = axios.create({
  baseURL: "",
  timeout: 60000,
});

// LLM calls are slow: about 1.5 min for a summary and about 2 min per repository
// (reviews run one after another), so AI endpoints get a much longer timeout.
const AI_TIMEOUT_MS = 30 * 60 * 1000;

// FastAPI validation errors (422) send `detail` as a list of {loc, msg}; turn it into readable text
// instead of "[object Object]", e.g. "full name: String should have at most 100 characters".
function describeErrorDetail(detail) {
  if (Array.isArray(detail)) {
    return detail
      .map((d) => {
        const field = Array.isArray(d?.loc) ? String(d.loc[d.loc.length - 1]).replace(/_/g, " ") : "";
        return `${field && field !== "body" ? `${field}: ` : ""}${d?.msg || "invalid value"}`;
      })
      .join("; ");
  }
  if (detail && typeof detail === "object") return detail.msg || "Request failed";
  return detail;
}

// Normalize expired-token errors (403 / 410) for consistent UI messaging.
apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error?.response?.status;
    const detail = describeErrorDetail(error?.response?.data?.detail) || error.message || "Request failed";
    if (status === 403 || status === 410) {
      error.isWindowExpired = true;
      error.friendlyMessage = detail || "The 5-minute submission window has closed.";
    } else {
      error.friendlyMessage = detail;
    }
    return Promise.reject(error);
  }
);

export const api = {
  // Core & Auth & Sessions
  getConfig() {
    return apiClient.get("/api/config").then((r) => r.data);
  },
  setPublicBaseUrl(userId, url) {
    return apiClient.post("/api/config/public-base-url", { user_id: userId, url }).then((r) => r.data);
  },
  login(payload) {
    return apiClient.post("/api/auth/login", payload).then((r) => r.data);
  },
  startSession(payload) {
    return apiClient.post("/api/session/start", payload).then((r) => r.data);
  },
  listSessions() {
    return apiClient.get("/api/sessions").then((r) => r.data);
  },
  getSessionReport(sessionId) {
    return apiClient.get(`/api/sessions/${encodeURIComponent(sessionId)}/report`).then((r) => r.data);
  },

  // Courses & Enrollments
  listCourses(studentId = null) {
    const params = studentId ? { student_id: studentId } : {};
    return apiClient.get("/api/courses", { params }).then((r) => r.data);
  },
  createCourse(payload) {
    return apiClient.post("/api/courses", payload).then((r) => r.data);
  },
  requestEnrollment(studentId, courseId) {
    return apiClient
      .post("/api/enroll", { student_id: studentId, course_id: courseId })
      .then((r) => r.data);
  },
  listPendingEnrollments() {
    return apiClient.get("/api/enroll/pending").then((r) => r.data);
  },
  approveEnrollment(enrollmentId) {
    return apiClient
      .post("/api/enroll/approve", { enrollment_id: enrollmentId })
      .then((r) => r.data);
  },
  importCourseStudents(courseId, file) {
    const formData = new FormData();
    formData.append("file", file);
    return apiClient
      .post(`/api/courses/${encodeURIComponent(courseId)}/import-students`, formData)
      .then((r) => r.data);
  },

  // Attendance
  uploadAttendanceFrame(sessionId, fileBlob, filename = "frame.jpg", intervalSeconds = 5) {
    const formData = new FormData();
    formData.append("session_id", sessionId);
    formData.append("interval_seconds", String(intervalSeconds));
    formData.append("file", fileBlob, filename);
    return apiClient.post("/api/attendance/frame", formData).then((r) => r.data);
  },
  countAttendancePhoto(file) {
    const formData = new FormData();
    formData.append("file", file);
    return apiClient.post("/api/attendance/count-photo", formData).then((r) => r.data);
  },
  triggerAttendanceCheckIn(sessionId, lecturerId = null, ttlSeconds = 300) {
    return apiClient
      .post("/api/attendance/checkin/trigger", {
        session_id: sessionId,
        lecturer_id: lecturerId,
        ttl_seconds: ttlSeconds,
      })
      .then((r) => r.data);
  },
  getCheckInDetails(token) {
    return apiClient.get(`/api/attendance/checkin/${encodeURIComponent(token)}`).then((r) => r.data);
  },
  submitAttendanceCheckIn(payload) {
    return apiClient.post("/api/attendance/checkin/submit", payload).then((r) => r.data);
  },
  getAttendanceStatus(sessionId) {
    return apiClient.get(`/api/attendance/status/${encodeURIComponent(sessionId)}`).then((r) => r.data);
  },
  stopAttendance(sessionId) {
    return apiClient
      .post(`/api/attendance/stop`, null, { params: { session_id: sessionId } })
      .then((r) => r.data);
  },
  async downloadAttendanceCsv(sessionId) {
    const response = await apiClient.get("/api/attendance/export", {
      params: { session_id: sessionId },
      responseType: "blob",
    });
    const url = window.URL.createObjectURL(new Blob([response.data], { type: "text/csv" }));
    const link = document.createElement("a");
    link.href = url;
    link.setAttribute("download", `attendance_${sessionId}.csv`);
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.URL.revokeObjectURL(url);
  },
  async downloadAttendanceXlsx(sessionId) {
    const response = await apiClient.get("/api/attendance/export-xlsx", {
      params: { session_id: sessionId },
      responseType: "blob",
    });
    const url = window.URL.createObjectURL(
      new Blob([response.data], {
        type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      })
    );
    const link = document.createElement("a");
    link.href = url;
    link.setAttribute("download", `attendance_${sessionId}.xlsx`);
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.URL.revokeObjectURL(url);
  },

  // Quiz
  uploadQuizExcel(file, sessionId = null) {
    const formData = new FormData();
    formData.append("file", file);
    if (sessionId) formData.append("session_id", sessionId);
    return apiClient.post("/api/quiz/upload-excel", formData).then((r) => r.data);
  },
  listQuestions() {
    return apiClient.get("/api/quiz/questions").then((r) => r.data);
  },
  triggerQuestion(sessionId, questionId = null, lecturerId = null) {
    return apiClient
      .post("/api/quiz/trigger", {
        session_id: sessionId,
        question_id: questionId,
        lecturer_id: lecturerId,
      })
      .then((r) => r.data);
  },
  getTokenQuestion(token) {
    return apiClient.get(`/api/quiz/token/${encodeURIComponent(token)}`).then((r) => r.data);
  },
  submitQuizAnswer(payload) {
    return apiClient.post("/api/quiz/submit", payload).then((r) => r.data);
  },

  // Polls
  createPoll(payload) {
    return apiClient.post("/api/poll/create", payload).then((r) => r.data);
  },
  listSessionPolls(sessionId) {
    return apiClient.get(`/api/poll/${encodeURIComponent(sessionId)}`).then((r) => r.data);
  },
  votePoll(payload) {
    return apiClient.post("/api/poll/vote", payload).then((r) => r.data);
  },
  closePoll(pollId) {
    return apiClient.post(`/api/poll/${encodeURIComponent(pollId)}/close`).then((r) => r.data);
  },

  // Forum
  listForumPosts(params = {}) {
    return apiClient.get("/api/forum/posts", { params }).then((r) => r.data);
  },
  createForumPost(payload) {
    return apiClient.post("/api/forum/posts", payload).then((r) => r.data);
  },
  markForumPostRead(postId) {
    return apiClient.post(`/api/forum/posts/${encodeURIComponent(postId)}/read`).then((r) => r.data);
  },

  // Course Forum (REST: threads + replies scoped to a course)
  listCoursePosts(courseId, userId) {
    return apiClient
      .get(`/api/courses/${encodeURIComponent(courseId)}/posts`, { params: { user_id: userId } })
      .then((r) => r.data);
  },
  createCoursePost(courseId, payload) {
    return apiClient
      .post(`/api/courses/${encodeURIComponent(courseId)}/posts`, payload)
      .then((r) => r.data);
  },
  createPostComment(postId, payload) {
    return apiClient
      .post(`/api/posts/${encodeURIComponent(postId)}/comments`, payload)
      .then((r) => r.data);
  },

  // AI Workflows
  summarizeLecture(file, sessionId, courseName, onUploadProgress, courseId = null) {
    const formData = new FormData();
    formData.append("file", file);
    if (sessionId) formData.append("session_id", sessionId);
    if (courseName) formData.append("course_name", courseName);
    if (courseId) formData.append("course_id", courseId);
    return apiClient
      .post("/api/ai/summarize-lecture", formData, { onUploadProgress, timeout: AI_TIMEOUT_MS })
      .then((r) => r.data);
  },
  listSummaries() {
    return apiClient.get("/api/ai/summaries").then((r) => r.data);
  },
  reviewHomework(repoUrls, sessionId = null, studentId = null) {
    return apiClient
      .post("/api/ai/review-homework", {
        session_id: sessionId,
        student_id: studentId,
        repo_urls: repoUrls,
      }, { timeout: AI_TIMEOUT_MS })
      .then((r) => r.data);
  },
  listHomeworkReviews(studentId = null) {
    const params = studentId ? { student_id: studentId } : {};
    return apiClient.get("/api/ai/reviews", { params }).then((r) => r.data);
  },
};
