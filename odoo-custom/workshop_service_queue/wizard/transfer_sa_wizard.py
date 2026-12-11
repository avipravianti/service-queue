# -*- coding: utf-8 -*-
from odoo import fields, models, _


class WorkshopTransferSaWizard(models.TransientModel):
    _name = "workshop.transfer.sa.wizard"
    _description = "Wizard Transfer Antrian ke SA Lain (E8)"

    ticket_id = fields.Many2one("workshop.queue.ticket", string="Tiket Antrian", required=True, readonly=True)
    branch_id = fields.Many2one("workshop.branch", string="Cabang", required=True, readonly=True)
    current_sa_id = fields.Many2one(
        "workshop.sa",
        string="SA Saat Ini",
        related="ticket_id.sa_id",
        readonly=True,
    )
    target_sa_id = fields.Many2one(
        "workshop.sa",
        string="SA Tujuan",
        required=True,
        domain="[('branch_id', '=', branch_id), ('active', '=', True), ('id', '!=', current_sa_id)]",
    )
    reason = fields.Text(
        string="Alasan Transfer",
        required=True,
        default="SA berhalangan / pembagian beban layanan",
    )

    def action_confirm_transfer(self):
        self.ensure_one()
        self.ticket_id.action_transfer_sa(self.target_sa_id.id, reason=self.reason)
        return {"type": "ir.actions.act_window_close"}
