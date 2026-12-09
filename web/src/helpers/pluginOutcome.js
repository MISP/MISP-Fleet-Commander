// A plugin action's answer on one server (`{status, data: {message, data: {successes, errors, skipped}}, error}`),
// as the server page shows it once run: a headline, then one line per thing done, failed or left as is

function texts(value) {
    return Array.isArray(value) ? value.filter(item => typeof item === "string" && item) : []
}

export function actionOutcome(answer) {
    if (!answer || typeof answer !== "object") {
        return null
    }
    const ok = answer.status === "success"
    const data = answer.data && typeof answer.data === "object" ? answer.data : {}
    const details = data.data && typeof data.data === "object" && !Array.isArray(data.data) ? data.data : {}
    const errors = texts(details.errors)
    // Errors are listed once: the plugin's own list, else the answer's
    const lines = [
        ...texts(details.successes).map(text => ({ kind: "done", text })),
        ...(errors.length ? errors : texts(answer.error)).map(text => ({ kind: "failed", text })),
        ...texts(details.skipped).map(text => ({ kind: "skipped", text })),
    ]
    let message = typeof data.message === "string" && data.message ? data.message : ""
    if (!message) {
        message = ok ? "Done" : (texts(answer.error)[0] || "Failed")
    }
    return { ok, message, lines }
}
