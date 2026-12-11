/** @odoo-module **/

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

const { Component, useState, onWillStart, onMounted, onWillUnmount } = owl;

export class WorkshopSADashboard extends Component {
    setup() {
        this.rpc = useService("rpc");
        this.actionService = useService("action");
        this.notification = useService("notification");

        this.state = useState({
            loading: true,
            busy: false,
            branchId: null,
            data: null,
            transferTicketId: null,
            transferTargetSaId: "",
            transferReason: "SA berhalangan / pembagian antrian",
        });

        this._refreshTimer = null;

        onWillStart(async () => {
            await this.loadDashboard();
        });

        onMounted(() => {
            this._refreshTimer = setInterval(() => {
                if (!this.state.busy) {
                    this.loadDashboard(true);
                }
            }, 5000);
        });

        onWillUnmount(() => {
            if (this._refreshTimer) {
                clearInterval(this._refreshTimer);
                this._refreshTimer = null;
            }
        });
    }

    async loadDashboard(silent = false) {
        if (!silent) {
            this.state.loading = true;
        }
        try {
            const res = await this.rpc("/workshop_queue/sa/api/dashboard", {
                branch_id: this.state.branchId,
            });
            if (res && res.ok) {
                this.state.data = res;
                if (!this.state.branchId && res.branch) {
                    this.state.branchId = res.branch.id;
                }
            } else if (!silent && res && res.error) {
                this.notification.add(res.error, { type: "danger" });
            }
        } catch (err) {
            if (!silent) {
                this.notification.add("Gagal memuat dashboard antrian.", { type: "danger" });
            }
        } finally {
            this.state.loading = false;
        }
    }

    async onBranchChange(ev) {
        this.state.branchId = parseInt(ev.target.value, 10) || null;
        await this.loadDashboard();
    }

    async runAction(action, ticketId = null, extra = {}) {
        this.state.busy = true;
        try {
            const res = await this.rpc("/workshop_queue/sa/api/action", {
                action,
                branch_id: this.state.branchId,
                ticket_id: ticketId,
                ...extra,
            });
            if (res && res.ok) {
                this.state.data = res;
                if (res.message) {
                    this.notification.add(res.message, { type: "success" });
                }
                if (action === "transfer") {
                    this.state.transferTicketId = null;
                    this.state.transferTargetSaId = "";
                }
            } else {
                this.notification.add((res && res.error) || "Aksi gagal dijalankan.", {
                    type: "warning",
                });
            }
        } catch (err) {
            this.notification.add("Terjadi kesalahan saat memproses aksi.", { type: "danger" });
        } finally {
            this.state.busy = false;
        }
    }

    openTicketForm(ticketId) {
        this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: "workshop.queue.ticket",
            res_id: ticketId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    openQuickCheckIn() {
        this.actionService.doAction({
            name: "Check-In Kendaraan",
            type: "ir.actions.act_window",
            res_model: "workshop.check.in.wizard",
            views: [[false, "form"]],
            target: "new",
            context: { default_branch_id: this.state.branchId },
        });
    }

    openQuickGateOut() {
        this.actionService.doAction({
            name: "Check Out / Gate Out",
            type: "ir.actions.act_window",
            res_model: "workshop.gate.out.wizard",
            views: [[false, "form"]],
            target: "new",
            context: { default_branch_id: this.state.branchId },
        });
    }

    openTransferBox(ticketId) {
        if (this.state.transferTicketId === ticketId) {
            this.state.transferTicketId = null;
        } else {
            this.state.transferTicketId = ticketId;
            this.state.transferTargetSaId = "";
        }
    }

    async confirmTransfer(ticketId) {
        if (!this.state.transferTargetSaId) {
            this.notification.add("Pilih SA tujuan terlebih dahulu.", { type: "warning" });
            return;
        }
        await this.runAction("transfer", ticketId, {
            target_sa_id: parseInt(this.state.transferTargetSaId, 10),
            reason: this.state.transferReason,
        });
    }

    canCallTicket(ticket) {
        const sa = this.state.data && this.state.data.current_sa;
        if (!sa) return false;
        if (sa.is_booking_only && ticket.queue_type !== "booking") return false;
        return true;
    }

    get otherSas() {
        if (!this.state.data) return [];
        const myId = this.state.data.current_sa ? this.state.data.current_sa.id : null;
        return (this.state.data.sa_list || []).filter((s) => s.id !== myId);
    }
}

WorkshopSADashboard.template = "workshop_service_queue.SADashboard";
registry.category("actions").add("workshop_service_queue.sa_dashboard", WorkshopSADashboard);
