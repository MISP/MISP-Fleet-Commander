import common from "./common"

const urls = {
    status: "/instance/app/status",
    action: "/instance/app/actions",
}

// Answers that are not a success still carry what to show (message, details, output, status)
function keepErrorAnswers(status) {
    return status !== 401 && status < 600
}

export default {
    status() {
        return common.getClient().get(urls.status).then(response => response.data)
    },
    // Resolves to { ok, message, details, output, status } whether the action succeeded or not
    runAction(action) {
        return common.getClient()
            .post(`${urls.action}/${action}`, {}, { validateStatus: keepErrorAnswers })
            .then((response) => {
                const data = response.data && typeof response.data === "object" ? response.data : {}
                const succeeded = response.status >= 200 && response.status < 300
                return {
                    ...data,
                    ok: succeeded && data.ok !== false,
                    message: data.message || (succeeded ? "Done" : `The server answered ${response.status}`),
                    details: Array.isArray(data.details) ? data.details : [],
                    output: data.output || null,
                    status: data.status || null,
                }
            })
    },
}
