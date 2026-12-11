# -*- coding: utf-8 -*-
import json
import logging
import re
import pytz
import requests
from datetime import datetime
from odoo import api, fields, models, _

_logger = logging.getLogger(__name__)


def normalize_license_plate(plate):
    """Normalize Indonesian license plate: uppercase, trimmed, collapsed spaces."""
    if not plate:
        return ""
    cleaned = re.sub(r"\s+", " ", plate.strip().upper())
    return cleaned


def compact_license_plate(plate):
    """Strip all non-alphanumeric characters for exact plate matching."""
    if not plate:
        return ""
    return re.sub(r"[^A-Z0-9]", "", plate.strip().upper())


class WorkshopIdmsError(Exception):
    """Raised when IDMS API is unreachable, down, or times out (Edge Case E7)."""


class WorkshopIdmsReservation(models.Model):
    _name = "workshop.idms.reservation"
    _description = "IDMS Mockup - Reservation"
    _order = "scheduled_arrival desc, id desc"

    name = fields.Char(string="No. Reservasi IDMS", required=True)
    branch_id = fields.Many2one(
        "workshop.branch",
        string="Cabang",
        required=True,
        default=lambda self: self.env["workshop.branch"].get_default_branch(),
        ondelete="cascade",
    )
    license_plate = fields.Char(string="Nomor Polisi", required=True, index=True)
    plate_compact = fields.Char(
        string="Nopol Compact",
        compute="_compute_plate_compact",
        store=True,
        index=True,
    )
    scheduled_arrival = fields.Datetime(
        string="Scheduled Arrival Date And Time",
        required=True,
        index=True,
    )
    customer_name = fields.Char(string="Nama Customer", required=True)
    customer_phone = fields.Char(string="No. Telepon")
    customer_type = fields.Selection(
        [("retail", "Retail"), ("fleet", "Fleet")],
        string="Tipe Customer",
        default="retail",
        required=True,
    )
    vehicle_brand = fields.Char(string="Merk Kendaraan", default="Toyota")
    vehicle_model = fields.Char(string="Model / Tipe Kendaraan")
    vehicle_year = fields.Char(string="Tahun")
    vehicle_color = fields.Char(string="Warna")
    service_notes = fields.Text(string="Keluhan / Jenis Service")
    state = fields.Selection(
        [
            ("confirmed", "Confirmed"),
            ("checked_in", "Checked In"),
            ("cancelled", "Cancelled"),
        ],
        string="Status Reservasi",
        default="confirmed",
        required=True,
    )

    @api.depends("license_plate")
    def _compute_plate_compact(self):
        for rec in self:
            rec.plate_compact = compact_license_plate(rec.license_plate)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("license_plate"):
                vals["license_plate"] = normalize_license_plate(vals["license_plate"])
        return super().create(vals_list)

    def write(self, vals):
        if vals.get("license_plate"):
            vals["license_plate"] = normalize_license_plate(vals["license_plate"])
        return super().write(vals)


class WorkshopIdmsVehicle(models.Model):
    _name = "workshop.idms.vehicle"
    _description = "IDMS Mockup - Vehicle Information & Work Order (PKB)"
    _order = "last_pkb_date desc, license_plate"

    branch_id = fields.Many2one(
        "workshop.branch",
        string="Cabang",
        required=True,
        default=lambda self: self.env["workshop.branch"].get_default_branch(),
        ondelete="cascade",
    )
    license_plate = fields.Char(string="Nomor Polisi", required=True, index=True)
    plate_compact = fields.Char(
        string="Nopol Compact",
        compute="_compute_plate_compact",
        store=True,
        index=True,
    )
    customer_name = fields.Char(string="Nama Customer", required=True)
    customer_phone = fields.Char(string="No. Telepon")
    customer_type = fields.Selection(
        [("retail", "Retail"), ("fleet", "Fleet")],
        string="Tipe Customer",
        default="retail",
        required=True,
    )
    vehicle_brand = fields.Char(string="Merk Kendaraan", default="Toyota")
    vehicle_model = fields.Char(string="Model / Tipe Kendaraan")
    vehicle_year = fields.Char(string="Tahun")
    vehicle_color = fields.Char(string="Warna")
    chassis_number = fields.Char(string="No. Rangka (VIN)")
    last_pkb_number = fields.Char(string="No. PKB / WO Terakhir")
    last_pkb_date = fields.Date(string="Tanggal PKB Terakhir")
    last_service_km = fields.Integer(string="KM Terakhir")
    pkb_payment_status = fields.Selection(
        [("unpaid", "Belum Lunas"), ("paid", "Lunas")],
        string="Status Pembayaran PKB Aktif",
        default="unpaid",
        required=True,
    )
    pkb_total_amount = fields.Float(string="Total Tagihan PKB")

    _sql_constraints = [
        (
            "branch_plate_uniq",
            "unique(branch_id, plate_compact)",
            "Data kendaraan IDMS untuk nomor polisi ini sudah ada di cabang tersebut!",
        ),
    ]

    @api.depends("license_plate")
    def _compute_plate_compact(self):
        for rec in self:
            rec.plate_compact = compact_license_plate(rec.license_plate)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("license_plate"):
                vals["license_plate"] = normalize_license_plate(vals["license_plate"])
        return super().create(vals_list)

    def write(self, vals):
        if vals.get("license_plate"):
            vals["license_plate"] = normalize_license_plate(vals["license_plate"])
        return super().write(vals)


class WorkshopIdmsQueueLog(models.Model):
    _name = "workshop.idms.queue.log"
    _description = "IDMS Integration & Service Queue Sync Log"
    _order = "create_date desc, id desc"

    branch_id = fields.Many2one("workshop.branch", string="Cabang", required=True, ondelete="cascade")
    ticket_id = fields.Many2one("workshop.queue.ticket", string="Tiket Antrian", ondelete="cascade")
    direction = fields.Selection(
        [("outbound", "Antrian -> IDMS"), ("inbound", "IDMS -> Antrian")],
        string="Arah",
        default="outbound",
        required=True,
    )
    endpoint = fields.Selection(
        [
            ("reservation_inquiry", "Reservation Inquiry"),
            ("vehicle_wo", "Vehicle Info / Work Order"),
            ("service_queue", "Service Queue"),
            ("pkb_check", "Cek PKB / Gate Out"),
        ],
        string="Endpoint IDMS",
        required=True,
    )
    action_type = fields.Char(string="Trigger / Aksi")
    license_plate = fields.Char(string="Nomor Polisi")
    payload_json = fields.Text(string="Request Payload (JSON)")
    response_json = fields.Text(string="Response Data (JSON)")
    status = fields.Selection(
        [
            ("synced", "Berhasil / Synced"),
            ("pending", "Pending Retry"),
            ("failed", "Gagal / Timeout"),
        ],
        string="Status",
        default="synced",
        required=True,
    )
    retry_count = fields.Integer(string="Jumlah Retry", default=0)
    error_message = fields.Text(string="Pesan Error")
    synced_at = fields.Datetime(string="Waktu Sinkron")


class WorkshopIdmsConnector(models.AbstractModel):
    """Service layer encapsulating IDMS API calls with Mockup & Live HTTP support."""

    _name = "workshop.idms.connector"
    _description = "IDMS Integration Connector Service"

    def _log_call(
        self,
        branch,
        endpoint,
        action_type,
        payload,
        response=None,
        status="synced",
        error_message=False,
        ticket=None,
        license_plate=False,
    ):
        return self.env["workshop.idms.queue.log"].sudo().create(
            {
                "branch_id": branch.id,
                "ticket_id": ticket.id if ticket else False,
                "direction": "outbound",
                "endpoint": endpoint,
                "action_type": action_type,
                "license_plate": license_plate or (ticket.license_plate if ticket else False),
                "payload_json": json.dumps(payload, default=str, indent=2),
                "response_json": json.dumps(response, default=str, indent=2) if response is not None else False,
                "status": status,
                "error_message": error_message,
                "synced_at": fields.Datetime.now() if status == "synced" else False,
            }
        )

    def _check_simulated_outage(self, branch, endpoint, action_type, payload, ticket=None, license_plate=False):
        if branch.idms_simulate_down:
            err = _("Simulasi IDMS Down / Connection Timeout aktif pada cabang %s.") % branch.name
            self._log_call(
                branch=branch,
                endpoint=endpoint,
                action_type=action_type,
                payload=payload,
                status="failed",
                error_message=err,
                ticket=ticket,
                license_plate=license_plate,
            )
            raise WorkshopIdmsError(err)

    def _live_request(self, branch, method, path, payload=None):
        url = "%s/%s" % ((branch.idms_base_url or "").rstrip("/"), path.lstrip("/"))
        headers = {"Content-Type": "application/json"}
        if branch.idms_api_key:
            headers["Authorization"] = "Bearer %s" % branch.idms_api_key
        timeout = branch.idms_timeout_seconds or 5
        try:
            resp = requests.request(
                method=method,
                url=url,
                json=payload if method != "GET" else None,
                params=payload if method == "GET" else None,
                headers=headers,
                timeout=timeout,
            )
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            raise WorkshopIdmsError(str(exc))

    def inquiry_reservation(self, branch, license_plate, check_in_dt=None):
        """
        Step 3 & 4a + Edge Case E2 (tolerance days 0..7) + E11 (duplicate booking -> closest time) + E7 (IDMS down).
        Returns dict of matched reservation or None if no booking within tolerance.
        """
        plate_norm = normalize_license_plate(license_plate)
        plate_comp = compact_license_plate(license_plate)
        check_in_dt = check_in_dt or fields.Datetime.now()
        payload = {
            "branch_code": branch.code,
            "license_plate": plate_norm,
            "check_in_time": fields.Datetime.to_string(check_in_dt),
            "tolerance_days": branch.booking_tolerance_days,
        }
        self._check_simulated_outage(
            branch, "reservation_inquiry", "check_in", payload, license_plate=plate_norm
        )

        if branch.idms_mode == "live":
            try:
                data = self._live_request(branch, "GET", "reservations/inquiry", payload)
                self._log_call(
                    branch,
                    "reservation_inquiry",
                    "check_in",
                    payload,
                    response=data,
                    status="synced",
                    license_plate=plate_norm,
                )
                return data.get("reservation") or None
            except WorkshopIdmsError as exc:
                self._log_call(
                    branch,
                    "reservation_inquiry",
                    "check_in",
                    payload,
                    status="failed",
                    error_message=str(exc),
                    license_plate=plate_norm,
                )
                raise

        # Mock mode: query local workshop.idms.reservation
        candidates = self.env["workshop.idms.reservation"].sudo().search(
            [
                ("branch_id", "=", branch.id),
                ("plate_compact", "=", plate_comp),
                ("state", "=", "confirmed"),
            ]
        )

        tz = pytz.timezone(branch.timezone or "Asia/Jakarta")
        check_in_local = pytz.UTC.localize(check_in_dt).astimezone(tz)
        tolerance = branch.booking_tolerance_days

        eligible = []
        for res in candidates:
            arr_local = pytz.UTC.localize(res.scheduled_arrival).astimezone(tz)
            day_diff = abs((arr_local.date() - check_in_local.date()).days)
            # Catatan #2: nilai 0 = tanpa batas (reservasi tanggal kapan pun dianggap Booking)
            # Nilai 1..7 = batas hari sebelum/sesudah tanggal booking
            if tolerance == 0 or day_diff <= tolerance:
                time_delta_sec = abs((res.scheduled_arrival - check_in_dt).total_seconds())
                eligible.append((time_delta_sec, res))

        matched = None
        if eligible:
            # Edge Case E11: jika ada booking ganda untuk nopol sama, ambil reservasi dengan jam terdekat
            eligible.sort(key=lambda item: item[0])
            res = eligible[0][1]
            matched = {
                "reservation_id": res.id,
                "reservation_no": res.name,
                "scheduled_arrival": res.scheduled_arrival,
                "customer_name": res.customer_name,
                "customer_phone": res.customer_phone,
                "customer_type": res.customer_type,
                "vehicle_brand": res.vehicle_brand,
                "vehicle_model": res.vehicle_model,
                "vehicle_year": res.vehicle_year,
                "vehicle_color": res.vehicle_color,
                "service_notes": res.service_notes,
            }

        self._log_call(
            branch,
            "reservation_inquiry",
            "check_in",
            payload,
            response={"found": bool(matched), "matched_count": len(eligible), "selected": matched},
            status="synced",
            license_plate=plate_norm,
        )
        return matched

    def inquiry_vehicle_wo(self, branch, license_plate):
        """
        Step 4b & Edge Case E1: tarik data Vehicle Information dan Work Order dengan tanggal PKB terakhir.
        Returns dict or None (New Customer).
        """
        plate_norm = normalize_license_plate(license_plate)
        plate_comp = compact_license_plate(license_plate)
        payload = {
            "branch_code": branch.code,
            "license_plate": plate_norm,
        }
        self._check_simulated_outage(branch, "vehicle_wo", "check_in", payload, license_plate=plate_norm)

        if branch.idms_mode == "live":
            try:
                data = self._live_request(branch, "GET", "vehicles/work-order", payload)
                self._log_call(
                    branch,
                    "vehicle_wo",
                    "check_in",
                    payload,
                    response=data,
                    status="synced",
                    license_plate=plate_norm,
                )
                return data.get("vehicle") or None
            except WorkshopIdmsError as exc:
                self._log_call(
                    branch,
                    "vehicle_wo",
                    "check_in",
                    payload,
                    status="failed",
                    error_message=str(exc),
                    license_plate=plate_norm,
                )
                raise

        vehicle = self.env["workshop.idms.vehicle"].sudo().search(
            [
                ("branch_id", "=", branch.id),
                ("plate_compact", "=", plate_comp),
            ],
            order="last_pkb_date desc, id desc",
            limit=1,
        )
        result = None
        if vehicle:
            result = {
                "vehicle_id": vehicle.id,
                "customer_name": vehicle.customer_name,
                "customer_phone": vehicle.customer_phone,
                "customer_type": vehicle.customer_type,
                "vehicle_brand": vehicle.vehicle_brand,
                "vehicle_model": vehicle.vehicle_model,
                "vehicle_year": vehicle.vehicle_year,
                "vehicle_color": vehicle.vehicle_color,
                "last_pkb_number": vehicle.last_pkb_number,
                "last_pkb_date": vehicle.last_pkb_date,
                "pkb_payment_status": vehicle.pkb_payment_status,
            }

        self._log_call(
            branch,
            "vehicle_wo",
            "check_in",
            payload,
            response={"found": bool(result), "vehicle": result},
            status="synced",
            license_plate=plate_norm,
        )
        return result

    def push_service_queue(self, ticket, event_type="check_in"):
        """
        Step 5 & Catatan #9: Kirim data antrian ke IDMS Service Queue saat Check In,
        saat dipanggil/assign SA, dan saat perubahan status.
        Returns True if synced, False if failed/queued for retry (E7).
        """
        branch = ticket.branch_id
        payload = {
            "branch_code": branch.code,
            "queue_number": ticket.name,
            "queue_date": str(ticket.queue_date),
            "queue_type": ticket.queue_type,
            "license_plate": ticket.license_plate,
            "check_in_time": fields.Datetime.to_string(ticket.check_in_time) if ticket.check_in_time else None,
            "sa_code": ticket.sa_id.code if ticket.sa_id else None,
            "sa_name": ticket.sa_id.name if ticket.sa_id else None,
            "counter_name": ticket.counter_name or None,
            "status": ticket.state,
            "event_type": event_type,
            "is_new_customer": ticket.is_new_customer,
        }

        if branch.idms_simulate_down:
            err = _("Simulasi IDMS Down aktif — pengiriman Service Queue ditunda untuk retry otomatis.")
            self._log_call(
                branch=branch,
                endpoint="service_queue",
                action_type=event_type,
                payload=payload,
                status="pending",
                error_message=err,
                ticket=ticket,
            )
            return False, err

        if branch.idms_mode == "live":
            try:
                resp = self._live_request(branch, "POST", "service-queues", payload)
                self._log_call(
                    branch=branch,
                    endpoint="service_queue",
                    action_type=event_type,
                    payload=payload,
                    response=resp,
                    status="synced",
                    ticket=ticket,
                )
                return True, False
            except WorkshopIdmsError as exc:
                self._log_call(
                    branch=branch,
                    endpoint="service_queue",
                    action_type=event_type,
                    payload=payload,
                    status="pending",
                    error_message=str(exc),
                    ticket=ticket,
                )
                return False, str(exc)

        # Mock mode succeeds immediately
        mock_response = {
            "ok": True,
            "idms_queue_ref": "IDMS-SQ-%s-%s" % (branch.code, ticket.name),
            "event_type": event_type,
            "received_at": fields.Datetime.to_string(fields.Datetime.now()),
        }
        self._log_call(
            branch=branch,
            endpoint="service_queue",
            action_type=event_type,
            payload=payload,
            response=mock_response,
            status="synced",
            ticket=ticket,
        )
        return True, False

    def check_pkb_gate_out(self, branch, ticket, license_plate):
        """
        Flow Diagram Gate Out & Catatan #6:
        Cek PKB di IDMS: tipe customer (Fleet vs Retail) dan status bayar (paid vs unpaid).
        Fleet boleh keluar tanpa lunas; Retail wajib lunas.
        """
        plate_norm = normalize_license_plate(license_plate or ticket.license_plate)
        plate_comp = compact_license_plate(plate_norm)
        payload = {
            "branch_code": branch.code,
            "license_plate": plate_norm,
            "queue_number": ticket.name if ticket else None,
            "pkb_number": ticket.current_pkb_number or ticket.last_pkb_number if ticket else None,
        }

        if branch.idms_mode == "live" and not branch.idms_simulate_down:
            try:
                data = self._live_request(branch, "GET", "pkb/payment-status", payload)
                self._log_call(
                    branch=branch,
                    endpoint="pkb_check",
                    action_type="gate_out",
                    payload=payload,
                    response=data,
                    status="synced",
                    ticket=ticket,
                    license_plate=plate_norm,
                )
                return {
                    "customer_type": data.get("customer_type", ticket.customer_type or "retail"),
                    "payment_status": data.get("payment_status", ticket.payment_status or "unpaid"),
                    "source": "live_idms",
                }
            except WorkshopIdmsError as exc:
                self._log_call(
                    branch=branch,
                    endpoint="pkb_check",
                    action_type="gate_out",
                    payload=payload,
                    status="failed",
                    error_message=str(exc),
                    ticket=ticket,
                    license_plate=plate_norm,
                )
                # Fallback to local ticket state if live API is temporarily unavailable
                return {
                    "customer_type": ticket.customer_type or "retail",
                    "payment_status": ticket.payment_status or "unpaid",
                    "source": "local_fallback",
                }

        # Mock mode: check local mock IDMS vehicle PKB status + ticket payment status
        vehicle = self.env["workshop.idms.vehicle"].sudo().search(
            [("branch_id", "=", branch.id), ("plate_compact", "=", plate_comp)],
            limit=1,
        )
        customer_type = ticket.customer_type or (vehicle.customer_type if vehicle else "retail")
        # Paid if either the ticket was marked paid (counter/kasir) OR the IDMS PKB record is already marked paid
        payment_status = "paid" if (
            ticket.payment_status == "paid" or (vehicle and vehicle.pkb_payment_status == "paid")
        ) else "unpaid"

        result = {
            "customer_type": customer_type,
            "payment_status": payment_status,
            "pkb_number": ticket.current_pkb_number or (vehicle.last_pkb_number if vehicle else False),
            "source": "mock_idms",
        }
        self._log_call(
            branch=branch,
            endpoint="pkb_check",
            action_type="gate_out",
            payload=payload,
            response=result,
            status="synced",
            ticket=ticket,
            license_plate=plate_norm,
        )
        return result
