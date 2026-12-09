import common from "./common"
import axios from "axios"

const urls = {
    index: `/plugins/index`,
    getIndexValues: `/plugins/indexValues`,
    getViewValues: `/plugins/viewValues`,
    actionParameters: `/plugins/actionParameters`,
    preview: `/plugins/preview`,
    notifications: `/plugins/notifications`,
    submitAction: `/plugins/doAction`,
    submitQuickAction: `/plugins/doQuickAction`,
}


export default {
    index(cb, errorCb) {
        const url = `${urls.index}`
        return common.getClient().get(url)
            .then((response) => {
                cb(response.data)
            }).catch(error => {
                common.handleError(error, errorCb)
            })
    },
    getIndexValues(cb, errorCb) {
        const url = common.appendFleetIDIfDefined(`${urls.getIndexValues}`)
        return common.getClient().get(url)
            .then((response) => {
                cb(response.data)
            }).catch(error => {
                common.handleError(error, errorCb)
            })
    },
    getViewValues(serverID, cb, errorCb) {
        const url = `${urls.getViewValues}/${serverID}`
        return common.getClient().get(url)
            .then((response) => {
                cb(response.data)
            }).catch(error => {
                common.handleError(error, errorCb)
            })
    },
    // The parameters of an action whose choices are listed from the servers it is about to run on
    getActionParameters(pluginID, serverIDs) {
        const url = `${urls.actionParameters}/${pluginID}`
        return common.getClient().post(url, { server_ids: serverIDs })
    },
    // What the action would do on each server with this form, before it runs
    getPreview(pluginID, serverIDs, data) {
        const url = `${urls.preview}/${pluginID}`
        return common.getClient().post(url, { server_ids: serverIDs, data })
    },
    submitAction(serverID, pluginID, data) {
        const url = `${urls.submitAction}/${serverID}/${pluginID}`
        return common.getClient().post(url, data)
    },
    submitQuickAction(serverID, pluginID, data) {
        const url = `${urls.submitQuickAction}/${serverID}/${pluginID}`
        return common.getClient().post(url, data)
    },
    getNotifications(serverID, cb, errorCb) {
        const url = `${urls.notifications}/${serverID}`
        return common.getClient().get(url)
            .then((response) => {
                cb(response.data)
            }).catch(error => {
                common.handleError(error, errorCb)
            })
    },
}
