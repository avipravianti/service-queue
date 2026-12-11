# -*- coding: utf-8 -*-
import logging
import re
from odoo import http, fields, _
from odoo.http import request
from odoo.exceptions import AccessError, UserError, ValidationError

_logger = logging.getLogger(__name__)


class WorkshopQueueController(http.Controller):
    # =========================================================================
    # HELPER METHODS
    # =========================================================================
    def _get_branch(self, branch_id=None):
        Branch = request.env["workshop.branch"].sudo()
        if branch_id:
            branch = Branch.browse(int(branch_id))
            if branch.exists() and branch.active:
                return branch
        return Branch.search([("active", "=", True)], limit=1)

    def _ensure_sa_access(self):
        if not request.env.user.has_group("workshop_service_queue.group_workshop_sa"):
            raise AccessError(_("Anda tidak memiliki hak akses Service Advisor."))

    def _serialize_ticket_backend(self, ticket):
        """Full ticket serialization for Backend SA & Security (includes IDMS vehicle/customer info)."""
        return {
            "id": ticket.id,
            "name": ticket.name,
            "queue_date": str(ticket.queue_date),
            "queue_type": ticket.queue_type,
            "queue_type_label": "Booking" if ticket.queue_type == "booking" else "Non-Booking",
            "state": ticket.state,
            "state_label": dict(ticket._fields["state"].selection).get(ticket.state, ticket.state),
            "license_plate": ticket.license_plate,
            "is_new_customer": ticket.is_new_customer,
            "customer_type": ticket.customer_type,
            "customer_type_label": "Fleet" if ticket.customer_type == "fleet" else "Retail",
            "customer_name": ticket.customer_name or ("Customer Baru" if ticket.is_new_customer else "-"),
            "customer_phone": ticket.customer_phone or "-",
            "vehicle_info": " ".join(
                filter(None, [ticket.vehicle_brand, ticket.vehicle_model, ticket.vehicle_year])
            )
            or "-",
            "vehicle_color": ticket.vehicle_color or "",
            "reservation_no": ticket.reservation_no or "",
            "last_pkb_number": ticket.last_pkb_number or "",
            "current_pkb_number": ticket.current_pkb_number or "",
            "service_notes": ticket.service_notes or "",
            "sa_id": ticket.sa_id.id if ticket.sa_id else False,
            "sa_name": ticket.sa_id.name if ticket.sa_id else "",
            "counter_name": ticket.counter_name or "",
            "recall_count": ticket.recall_count,
            "absent_count": ticket.absent_count,
            "counter_called": ticket.counter_called,
            "payment_status": ticket.payment_status,
            "gate_pass_token": ticket.gate_pass_token or "",
            "idms_sync_status": ticket.idms_sync_status,
            "check_in_time": fields.Datetime.to_string(ticket.check_in_time) if ticket.check_in_time else "",
            "waiting_minutes": round(ticket.waiting_minutes, 1),
            "service_minutes": round(ticket.service_minutes, 1),
            "can_edit_plate": ticket.state == "check_in",
        }

    # =========================================================================
    # 1. MONITOR TV DISPLAY (PUBLIC FULLSCREEN, 2+ MONITORS REAL-TIME SYNC)
    # =========================================================================
    @http.route(
        ["/workshop_queue/tv", "/workshop_queue/tv/<int:branch_id>"],
        type="http",
        auth="public",
        website=False,
    )
    def tv_display_page(self, branch_id=None, **kwargs):
        branch = self._get_branch(branch_id or kwargs.get("branch_id"))
        branches = request.env["workshop.branch"].sudo().search([("active", "=", True)])
        return request.render(
            "workshop_service_queue.tv_display_page",
            {
                "branch": branch,
                "branches": branches,
            },
        )

    @http.route("/workshop_queue/tv/data", type="json", auth="public", csrf=False)
    def tv_display_data(self, branch_id=None, **kwargs):
        """
        Data untuk Monitor TV (di-poll tiap beberapa detik oleh browser).
        Catatan #8: hanya nomor antrian & tujuan meja/kasir, TANPA data customer/kendaraan.
        """
        branch = self._get_branch(branch_id)
        if not branch:
            return {"error": _("Cabang bengkel belum dikonfigurasi.")}

        today = branch.get_branch_today()
        tickets = request.env["workshop.queue.ticket"].sudo().search(
            [("branch_id", "=", branch.id), ("queue_date", "=", today)],
            order="priority_rank asc, sequence_number asc, id asc",
        )

        def _row(t, target=None):
            return {
                "id": t.id,
                "queue_number": t.name,
                "license_plate": t.license_plate or "",
                "queue_type": t.queue_type,
                "state": t.state,
                "counter_name": target or t.counter_name or "",
            }

        def _by_type(qtype, states):
            return [_row(t) for t in tickets if t.queue_type == qtype and t.state in states]

        def _spoken_queue(num):
            m = re.match(r"^([A-Za-z]+)-?0*(\d+)$", (num or "").strip())
            return "%s %s" % (m.group(1).upper(), m.group(2)) if m else (num or "")

        def _spoken_plate(plate):
            tokens = re.sub(r"\s+", " ", (plate or "").strip().upper()).split(" ")
            return ", ".join(" ".join(list(tok)) for tok in tokens if tok)

        # Riwayat panggilan: gabungan panggilan meja SA & panggilan kasir (untuk TV & antrian suara FIFO E10)
        calls = []
        for t in tickets:
            q_spoken = _spoken_queue(t.name)
            p_spoken = _spoken_plate(t.license_plate)
            if t.last_called_time:
                counter = t.counter_name or "Meja SA"
                row = _row(t)
                row["call_key"] = "sa-%d-%s" % (t.id, fields.Datetime.to_string(t.last_called_time))
                row["spoken_text"] = (
                    "Nomor antrian %s, kendaraan %s, silakan menuju %s"
                    % (q_spoken, p_spoken, counter)
                )
                calls.append((t.last_called_time, row))
            if t.counter_call_time:
                row = _row(t, target="KASIR")
                row["call_key"] = "kasir-%d-%s" % (t.id, fields.Datetime.to_string(t.counter_call_time))
                row["spoken_text"] = (
                    "Nomor antrian %s, kendaraan %s, silakan menuju kasir untuk pembayaran"
                    % (q_spoken, p_spoken)
                )
                calls.append((t.counter_call_time, row))
        calls.sort(key=lambda c: c[0], reverse=True)
        recent_calls = [c[1] for c in calls[:6]]
        # Semua event panggilan hari ini urut kronologis (FIFO) untuk antrian suara di TV
        voice_events = [c[1] for c in reversed(calls)]

        return {
            "branch": {"id": branch.id, "name": branch.name, "code": branch.code},
            "queue_date": today.strftime("%d %B %Y"),
            "current_call": recent_calls[0] if recent_calls else None,
            "recent_calls": recent_calls,
            "voice_events": voice_events,
            "booking_called": _by_type("booking", ("called",)),
            "booking_waiting": _by_type("booking", ("check_in", "absent")),
            "non_booking_called": _by_type("non_booking", ("called",)),
            "non_booking_waiting": _by_type("non_booking", ("check_in", "absent")),
            "cashier_calls": [
                _row(t, target="KASIR")
                for t in tickets
                if t.state == "finish" and t.counter_called and t.payment_status == "unpaid"
            ],
            "summary": {
                "in_progress": len(tickets.filtered(lambda t: t.state == "in_progress")),
                "total_today": len(tickets),
            },
        }

    # =========================================================================
    # 2. SA BACKEND OWL DASHBOARD API
    # =========================================================================
    @http.route("/workshop_queue/sa/api/dashboard", type="json", auth="user")
    def sa_api_dashboard(self, branch_id=None, **kwargs):
        self._ensure_sa_access()
        SA = request.env["workshop.sa"]
        Branch = request.env["workshop.branch"]
        is_admin = request.env.user.has_group("workshop_service_queue.group_workshop_admin")
        branches = Branch.search([("active", "=", True)])
        current_sa = SA.get_current_user_sa(branch_id=int(branch_id) if branch_id else None)
        if branch_id:
            branch = Branch.browse(int(branch_id))
        elif current_sa:
            branch = current_sa.branch_id
        else:
            branch = branches[:1]

        if not branch:
            return {"ok": False, "error": _("Belum ada cabang bengkel yang aktif.")}

        today = branch.get_branch_today()
        tickets = request.env["workshop.queue.ticket"].search(
            [("branch_id", "=", branch.id), ("queue_date", "=", today)],
            order="priority_rank asc, sequence_number asc, id asc",
        )
        branch_sas = SA.search([("branch_id", "=", branch.id), ("active", "=", True)])

        my_active = (
            tickets.filtered(
                lambda t: t.sa_id == current_sa and t.state in ("called", "in_progress", "finish")
            )
            if current_sa
            else request.env["workshop.queue.ticket"]
        )
        waiting_booking = tickets.filtered(lambda t: t.state == "check_in" and t.queue_type == "booking")
        waiting_non_booking = tickets.filtered(lambda t: t.state == "check_in" and t.queue_type == "non_booking")
        absent_list = tickets.filtered(lambda t: t.state == "absent")
        in_service_all = tickets.filtered(lambda t: t.state in ("called", "in_progress", "finish"))
        completed_list = tickets.filtered(lambda t: t.state in ("gate_out", "no_show", "cancelled"))

        handled = tickets.filtered(lambda t: t.state in ("in_progress", "finish", "gate_out"))
        wait_vals = [t.waiting_minutes for t in handled if t.waiting_minutes > 0]
        svc_vals = [t.service_minutes for t in handled if t.service_minutes > 0]

        return {
            "ok": True,
            "is_admin_monitor": is_admin,
            "branch": {
                "id": branch.id,
                "name": branch.name,
                "code": branch.code,
                "closing_hour": branch.closing_hour,
                "booking_tolerance_days": branch.booking_tolerance_days,
                "idms_mode": branch.idms_mode,
                "idms_simulate_down": branch.idms_simulate_down,
                "tv_url": "/workshop_queue/tv/%d" % branch.id,
            },
            "branches": [{"id": b.id, "name": b.name} for b in branches],
            "current_sa": (
                {
                    "id": current_sa.id,
                    "name": current_sa.name,
                    "code": current_sa.code,
                    "counter_name": current_sa.counter_name,
                    "is_booking_only": current_sa.is_booking_only,
                    "is_online": current_sa.is_online,
                }
                if current_sa
                else None
            ),
            "sa_list": [
                {
                    "id": s.id,
                    "name": s.name,
                    "counter_name": s.counter_name,
                    "is_booking_only": s.is_booking_only,
                    "is_online": s.is_online,
                }
                for s in branch_sas
            ],
            "queue_date": str(today),
            "my_active": [self._serialize_ticket_backend(t) for t in my_active],
            "waiting_booking": [self._serialize_ticket_backend(t) for t in waiting_booking],
            "waiting_non_booking": [self._serialize_ticket_backend(t) for t in waiting_non_booking],
            "absent_list": [self._serialize_ticket_backend(t) for t in absent_list],
            "in_service_all": [self._serialize_ticket_backend(t) for t in in_service_all],
            "completed_list": [self._serialize_ticket_backend(t) for t in completed_list],
            "kpi": {
                "total_today": len(tickets),
                "waiting_total": len(waiting_booking) + len(waiting_non_booking),
                "waiting_booking": len(waiting_booking),
                "waiting_non_booking": len(waiting_non_booking),
                "in_progress": len(tickets.filtered(lambda t: t.state == "in_progress")),
                "finish": len(tickets.filtered(lambda t: t.state == "finish")),
                "gate_out": len(tickets.filtered(lambda t: t.state == "gate_out")),
                "no_show": len(tickets.filtered(lambda t: t.state == "no_show")),
                "avg_wait_min": round(sum(wait_vals) / len(wait_vals), 1) if wait_vals else 0.0,
                "avg_service_min": round(sum(svc_vals) / len(svc_vals), 1) if svc_vals else 0.0,
            },
        }

    @http.route("/workshop_queue/sa/api/action", type="json", auth="user")
    def sa_api_action(self, action="", branch_id=None, ticket_id=None, target_sa_id=None, reason="", **kwargs):
        self._ensure_sa_access()
        if request.env.user.has_group("workshop_service_queue.group_workshop_admin"):
            return {
                "ok": False,
                "error": _("Mode Monitoring Admin hanya dapat melihat aktivitas SA (tidak dapat memproses panggilan SA)."),
            }
        Ticket = request.env["workshop.queue.ticket"]
        try:
            message = ""
            if action == "call_next":
                ticket = Ticket.action_call_next(branch_id=int(branch_id) if branch_id else None)
                message = _("Memanggil nomor antrian %s (%s) ke %s.") % (
                    ticket.name,
                    ticket.license_plate,
                    ticket.counter_name,
                )
            elif action == "toggle_online":
                sa = request.env["workshop.sa"].get_current_user_sa(
                    branch_id=int(branch_id) if branch_id else None
                )
                if not sa:
                    raise UserError(_("Profil SA Anda tidak ditemukan."))
                sa.write({"is_online": not sa.is_online})
                message = _("Status SA diubah menjadi %s.") % ("Online" if sa.is_online else "Offline")
            else:
                ticket = Ticket.browse(int(ticket_id))
                if not ticket.exists():
                    raise UserError(_("Tiket antrian tidak ditemukan."))
                if action == "call":
                    ticket.action_call_ticket()
                    message = _("Memanggil nomor antrian %s ke %s.") % (ticket.name, ticket.counter_name)
                elif action == "recall":
                    ticket.action_recall()
                    message = _("Panggil ulang nomor antrian %s (ke-%d).") % (ticket.name, ticket.recall_count)
                elif action == "absent":
                    ticket.action_mark_absent()
                    message = _("Antrian %s ditandai Tidak Hadir (masih bisa dipanggil ulang hingga jam tutup).") % ticket.name
                elif action == "start":
                    ticket.action_start_service()
                    message = _("Layanan untuk %s dimulai (On Progress).") % ticket.name
                elif action == "finish":
                    ticket.action_finish_service()
                    message = _("Layanan untuk %s selesai (Finish). Silakan klik Counter Call untuk panggil ke kasir.") % ticket.name
                elif action == "counter_call":
                    ticket.action_counter_call()
                    message = _("Counter Call dipicu: %s dipanggil ke kasir.") % ticket.name
                elif action == "mark_paid":
                    ticket.action_mark_paid()
                    message = _("Pembayaran %s lunas. QR Gate Pass diterbitkan: %s") % (
                        ticket.name,
                        ticket.gate_pass_token,
                    )
                elif action == "transfer":
                    if not target_sa_id:
                        raise UserError(_("Pilih SA tujuan terlebih dahulu."))
                    ticket.action_transfer_sa(int(target_sa_id), reason=reason or "Transfer via SA Dashboard")
                    message = _("Antrian %s berhasil ditransfer ke %s.") % (
                        ticket.name,
                        ticket.sa_id.name,
                    )
                elif action == "cancel":
                    ticket.action_cancel(reason=reason or "Dibatalkan via SA Dashboard")
                    message = _("Antrian %s dibatalkan.") % ticket.name
                elif action == "retry_idms":
                    count = ticket.action_retry_idms_sync()
                    message = (
                        _("Sinkronisasi ulang IDMS berhasil untuk %s.") % ticket.name
                        if count
                        else _("Sinkronisasi ulang IDMS masih gagal: %s") % (ticket.idms_last_error or "-")
                    )
                else:
                    raise UserError(_("Aksi tidak dikenal: %s") % action)

            data = self.sa_api_dashboard(branch_id=branch_id)
            data["message"] = message
            return data
        except (UserError, ValidationError) as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:
            _logger.exception("SA dashboard action error")
            return {"ok": False, "error": str(exc)}

    # =========================================================================
    # 4. QR GATE PASS PAGE (PRINT / DISPLAY ON CUSTOMER PHONE)
    # =========================================================================
    @http.route("/workshop_queue/gate_pass/<string:token>", type="http", auth="public", website=False)
    def gate_pass_page(self, token, **kwargs):
        ticket = request.env["workshop.queue.ticket"].sudo().search(
            [("gate_pass_token", "=", token)], limit=1
        )
        return request.render(
            "workshop_service_queue.gate_pass_page",
            {
                "ticket": ticket,
                "token": token,
            },
        )
