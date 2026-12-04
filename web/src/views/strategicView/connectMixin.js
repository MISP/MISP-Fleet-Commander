// The Strategic View's sync links set up from the map: connect mode (the gesture), the connect panel's plan and job,
// the map while they are open, removing a link and undoing a setup. Mixed into the view, which owns the map.

import topologyApi from "@/api/topology"
import { isFinalJob } from "@/helpers/jobs"
import {
    defaultForm, edgeOfMechanism, endCheck, formReady, isProposalEdge, planRequest, proposalView, removalView, setupMechanism, setupPhase,
} from "./map/provisionModel"

const PLAN_DELAY = 250
const FAILED_EDGE_MS = 2500

function emptyConnect() {
    return {
        // Connect mode on the map: the gesture picks two servers
        mode: false,
        // The panel: the pair and the choices, the plan for them, the job that sets it up
        open: false,
        form: defaultForm(),
        plan: null,
        planning: false,
        planError: "",
        starting: false,
        startError: "",
        jobId: null,
        // The rolled-back edge stays red a moment
        failedEdge: false,
    }
}

export const connectMixin = {
    data() {
        return {
            connect: emptyConnect(),
            connectEnds: null,
            // A removal weighed in its modal: the mechanism, its edge, the plan
            removal: { open: false, mechanism: null, edgeId: null, plan: null, loading: false, error: "", running: false },
        }
    },
    beforeCreate() {
        this.planTimer = null
        this.planToken = 0
        this.endsToken = 0
        this.failedTimer = null
    },
    beforeDestroy() {
        clearTimeout(this.planTimer)
        clearTimeout(this.failedTimer)
    },
    computed: {
        connectJob() {
            return this.connect.jobId ? this.$store.getters["jobs/job"](this.connect.jobId) : null
        },
        connectPhase() {
            return setupPhase(this.connectJob)
        },
        // The map while the connect panel is open: the drawn edge and the servers it would newly reach
        provisionView() {
            if (!this.connect.open || !formReady(this.connect.form)) {
                return null
            }
            const phase = this.connect.failedEdge ? "failed" : this.connectJob && !isFinalJob(this.connectJob) ? "pending" : "proposed"
            const landed = this.connectPhase === "done" || this.connectPhase === "test_failed"
            if (landed && edgeOfMechanism(this.topology, setupMechanism(this.connectJob))) {
                return null  // The real edge is on the map
            }
            if (this.connectJob && isFinalJob(this.connectJob) && !landed && !this.connect.failedEdge) {
                return null  // Not set up: nothing to draw
            }
            return proposalView(this.connect.form, this.connectJob ? null : this.connect.plan, phase)
        },
        removalMapView() {
            return this.removal.open && this.removal.plan ? removalView(this.removal.plan, this.removal.edgeId) : null
        },
        // What the map draws over the lens: a weighed removal, else the open connect panel
        connectOverlay() {
            return this.removalMapView || this.provisionView
        },
    },
    watch: {
        connectPhase(phase, previous) {
            if (!phase || phase === previous) {
                return
            }
            if (phase === "rolled_back" || phase === "stopped" || phase === "failed") {
                this.connect.failedEdge = true
                clearTimeout(this.failedTimer)
                this.failedTimer = setTimeout(() => {
                    this.connect.failedEdge = false
                }, FAILED_EDGE_MS)
            }
            if (isFinalJob(this.connectJob)) {
                this.connectEndsStale()
            }
        },
        // A setup done (or created with a failed test): once the map holds the new link, it is selected
        topology() {
            this.followSetup()
            this.connectEndsStale()
        },
        connectJob() {
            this.followSetup()
        },
        // Links are drawn on the Map lens only (the other lenses give edges their own meaning)
        lens(lens) {
            if (lens !== "map") {
                this.connect.mode = false
                if (this.connect.open && !(this.connectJob && !isFinalJob(this.connectJob))) {
                    this.closeConnect()
                }
            }
        },
    },
    methods: {
        // ---- Which servers can be joined (asked when connecting starts, again after a change of the map)
        loadConnectEnds() {
            const fleet = this.selectedFleet
            if (!fleet) {
                return Promise.resolve()
            }
            const token = ++this.endsToken
            return topologyApi.syncEnds(fleet.id).then((ends) => {
                if (token === this.endsToken) {
                    this.connectEnds = ends
                }
            }).catch(() => {
                if (token === this.endsToken) {
                    this.connectEnds = { nodes: {} }
                }
            })
        },
        connectEndsStale() {
            if (this.connect.mode || this.connect.open) {
                this.loadConnectEnds()
            } else {
                this.connectEnds = null
            }
        },

        // ---- Connect mode
        toggleConnectMode() {
            if (this.connect.mode) {
                this.stopConnectMode()
            } else {
                this.startConnectMode()
            }
        },
        startConnectMode() {
            if (this.connect.open && this.connectJob && !isFinalJob(this.connectJob)) {
                return  // A setup is running: its panel stays
            }
            if (this.lens !== "map") {
                this.setLens("map")
            }
            this.closeConnect()
            this.select(null)
            this.connect.mode = true
            this.loadConnectEnds()
        },
        stopConnectMode() {
            this.connect.mode = false
        },
        // The gesture drew a pair (Pivotick's hook was vetoed: the map draws the proposed edge itself)
        onMapConnect({ from, to }) {
            this.connect.mode = false
            this.openConnect(from, to)
        },
        // "Connect to…" in a server's panel: the source is picked, the target comes from the map or the picker
        connectFrom(key) {
            if (this.lens !== "map") {
                this.setLens("map")
            }
            this.connect.mode = false
            this.openConnect(key, null)
        },
        openConnect(source, target) {
            clearTimeout(this.failedTimer)
            const kept = this.connect.open && !this.connect.jobId ? this.connect.form : null
            this.connect = Object.assign(emptyConnect(), { open: true })
            this.connect.form = Object.assign(defaultForm(source, target), kept ? { mechanism: kept.mechanism, both: kept.both } : {})
            this.select(null)
            if (!this.connectEnds) {
                this.loadConnectEnds()
            }
            this.schedulePlan(0)
        },
        closeConnect() {
            clearTimeout(this.planTimer)
            clearTimeout(this.failedTimer)
            this.planToken += 1
            this.connect = emptyConnect()
        },
        // A map click while the panel waits for an end fills it; true when it did
        pickEndFromMap(key) {
            if (!this.connect.open || this.connect.jobId || !key || !this.index.nodes.has(key)) {
                return false
            }
            const form = this.connect.form
            if (form.source && form.target) {
                return false
            }
            // Not known yet which servers can be ends: the pick stands, the plan says if it can't be one
            const check = this.connectEnds ? endCheck(this.connectEnds, key) : { ok: true, reason: null }
            if (!check.ok || key === form.source) {
                const reason = key === form.source ? "This server is the other end." : check.reason
                this.$bvToast.toast(reason, { title: `${this.index.labels.get(key) || key} can't be picked`, variant: "warning", autoHideDelay: 4000 })
                return true
            }
            this.setConnectForm(form.source ? { target: key } : { source: key })
            return true
        },
        setConnectForm(changes) {
            if (this.connect.jobId) {
                return
            }
            this.connect.form = Object.assign({}, this.connect.form, changes)
            // Another server or another way: what was chosen for the previous one may not apply
            if ("source" in changes || "target" in changes || "mechanism" in changes) {
                Object.assign(this.connect.form, { email: "", roleId: null, url: "", name: "" })
            }
            this.connect.startError = ""
            this.schedulePlan(PLAN_DELAY)
        },
        schedulePlan(delay) {
            clearTimeout(this.planTimer)
            this.planToken += 1
            if (!formReady(this.connect.form)) {
                this.connect.plan = null
                this.connect.planning = false
                return
            }
            this.connect.planning = true
            this.planTimer = setTimeout(() => this.askPlan(), delay)
        },
        askPlan() {
            const fleet = this.selectedFleet
            if (!fleet || !formReady(this.connect.form)) {
                return
            }
            const token = ++this.planToken
            this.connect.planning = true
            this.connect.planError = ""
            topologyApi.syncPlan(fleet.id, planRequest(this.connect.form)).then((plan) => {
                if (token === this.planToken) {
                    this.connect.plan = plan
                }
            }).catch((error) => {
                if (token === this.planToken) {
                    this.connect.plan = null
                    this.connect.planError = typeof error === "string" ? error : "The server did not answer."
                }
            }).finally(() => {
                if (token === this.planToken) {
                    this.connect.planning = false
                }
            })
        },
        async startSetup() {
            const fleet = this.selectedFleet
            if (!fleet || this.connect.starting || !formReady(this.connect.form)) {
                return
            }
            this.connect.starting = true
            this.connect.startError = ""
            try {
                const answer = await topologyApi.syncCreate(fleet.id, planRequest(this.connect.form))
                this.$store.commit("jobs/setJob", answer.job)
                // The panel shows its progress; the notifier announces its end if the panel is closed by then
                this.$store.commit("jobs/track", answer.job_id)
                this.connect.jobId = answer.job_id
                this.$store.dispatch("jobs/fetch", answer.job_id).catch(() => {})
            } catch (error) {
                this.connect.startError = typeof error === "string" ? error : "The server did not answer."
            } finally {
                this.connect.starting = false
            }
        },
        // A setup shown from its job (`?setup=<job id>`, the Jobs page): its ends and choices come from the job
        openSetupJob(jobID) {
            this.$store.dispatch("jobs/fetch", jobID).then((job) => {
                if (!job || job.kind !== "sync_link" || !job.params || job.params.action !== "create") {
                    return
                }
                if (this.lens !== "map") {
                    this.setLens("map")
                }
                this.connect = Object.assign(emptyConnect(), { open: true, jobId: jobID })
                this.connect.form = Object.assign(defaultForm(job.params.source, job.params.target), {
                    mechanism: job.params.mechanism, both: Boolean(job.params.both), paused: Boolean(job.params.paused),
                })
                this.select(null)
            }).catch(() => {
                this.$bvToast.toast("This setup is no longer available.", { title: "Sync link", variant: "warning" })
            })
        },
        followSetup() {
            const phase = this.connectPhase
            if (!this.connect.open || (phase !== "done" && phase !== "test_failed")) {
                return
            }
            const edge = edgeOfMechanism(this.topology, setupMechanism(this.connectJob))
            if (edge && phase === "done") {
                const mechanism = setupMechanism(this.connectJob)
                this.closeConnect()
                this.focusMechanism = mechanism
                this.select(edge.id)
                this.$nextTick(() => this.locate(edge.id))
            }
        },
        // The link the setup made, opened in its panel (its rules, its URL)
        openSetupLink() {
            const edge = edgeOfMechanism(this.topology, setupMechanism(this.connectJob))
            if (edge) {
                const mechanism = setupMechanism(this.connectJob)
                this.closeConnect()
                this.focusMechanism = mechanism
                this.select(edge.id)
                this.$nextTick(() => this.locate(edge.id))
            }
        },
        openAlreadyLinked(mechanismId) {
            const edge = edgeOfMechanism(this.topology, mechanismId)
            if (edge) {
                this.closeConnect()
                this.focusMechanism = mechanismId
                this.select(edge.id)
                this.$nextTick(() => this.locate(edge.id))
            }
        },

        // ---- Removing a link, undoing a setup
        askRemove({ mechanism, edgeId }) {
            const fleet = this.selectedFleet
            if (!fleet) {
                return
            }
            this.removal = { open: true, mechanism, edgeId, plan: null, loading: true, error: "", running: false }
            topologyApi.syncRemovePlan(fleet.id, mechanism).then((plan) => {
                if (this.removal.mechanism === mechanism) {
                    this.removal.plan = plan
                }
            }).catch((error) => {
                if (this.removal.mechanism === mechanism) {
                    this.removal.error = typeof error === "string" ? error : "The server did not answer."
                }
            }).finally(() => {
                if (this.removal.mechanism === mechanism) {
                    this.removal.loading = false
                }
            })
        },
        askUndo(jobID) {
            const fleet = this.selectedFleet
            if (!fleet) {
                return
            }
            this.removal = { open: true, mechanism: null, edgeId: null, plan: null, loading: true, error: "", running: false, jobId: jobID }
            topologyApi.syncUndoPlan(fleet.id, jobID).then((plan) => {
                if (this.removal.jobId === jobID) {
                    this.removal.plan = plan
                }
            }).catch((error) => {
                if (this.removal.jobId === jobID) {
                    this.removal.error = typeof error === "string" ? error : "The server did not answer."
                }
            }).finally(() => {
                if (this.removal.jobId === jobID) {
                    this.removal.loading = false
                }
            })
        },
        closeRemoval() {
            this.removal = { open: false, mechanism: null, edgeId: null, plan: null, loading: false, error: "", running: false }
        },
        async confirmRemoval(mode) {
            const fleet = this.selectedFleet
            const removal = this.removal
            if (!fleet || !removal.plan || removal.running) {
                return
            }
            removal.running = true
            removal.error = ""
            try {
                const answer = removal.mechanism
                    ? await topologyApi.syncRemove(fleet.id, removal.mechanism, mode)
                    : await topologyApi.syncUndo(fleet.id, removal.jobId)
                this.$store.commit("jobs/setJob", answer.job)
                this.$store.commit("jobs/track", answer.job_id)
                this.$store.dispatch("jobs/fetch", answer.job_id).catch(() => {})
                if (this.connect.open && removal.jobId && removal.jobId === this.connect.jobId) {
                    this.closeConnect()
                }
                this.closeRemoval()
                this.$bvToast.toast(`${answer.job.title}: running. The map follows when it is done.`, {
                    title: "Sync link", variant: "info", to: { name: "jobs.view", params: { job_id: answer.job_id } },
                })
            } catch (error) {
                removal.error = typeof error === "string" ? error : "The server did not answer."
            } finally {
                removal.running = false
            }
        },
        // A conflict the new link would carry, in the Organisations lens
        showOrganisation(uuid) {
            this.closeConnect()
            this.select(null)
            this.orgWanted = String(uuid)
            if (this.lens === "organisations") {
                if (this.organisations && !this.orgLoading) {
                    this.applyWantedOrganisation()
                }
            } else {
                this.setLens("organisations")
            }
        },
        // Esc: connect mode first, then the connect panel (a running setup's panel stays); true when it did something
        escapeConnect() {
            if (this.connect.mode) {
                this.stopConnectMode()
                return true
            }
            if (this.connect.open && !(this.connectJob && !isFinalJob(this.connectJob))) {
                this.closeConnect()
                return true
            }
            return false
        },
        isProposalEdge,
    },
}
