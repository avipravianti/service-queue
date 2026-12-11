# -*- coding: utf-8 -*-
{
    "name": "Workshop Service Queue (Sistem Antrian Service Bengkel)",
    "summary": "Backend sistem antrian service bengkel, integrasi IDMS (mockup & API), SA Dashboard, Laporan KPI, dan Monitor TV.",
    "description": """
Sistem Antrian Service Bengkel (Odoo 16)
========================================
Fitur utama:
- Check-In & Gate Out kendaraan langsung di backend Odoo (wizard & Dashboard SA)
- Integrasi IDMS (Reservation Inquiry, Vehicle Info/WO, Service Queue Sync, Cek PKB Gate Out) dengan data mockup bawaan & mode Live API + fallback otomatis saat IDMS down (E7)
- Penomoran antrian terpisah Booking (B-001) & Non-Booking (N-001), reset otomatis setiap hari pukul 00:00 (E9)
- Toleransi hari booking 0-7 hari (E2), pemilihan booking jam terdekat (E11), validasi duplikat check-in (E3), edit nopol sebelum dipanggil dengan audit log (E4)
- Prioritas panggilan Booking, pembatasan SA Khusus Booking, database row-locking anti bentrok antar SA (E6), transfer ke SA lain (E8)
- Penanganan Tidak Hadir & auto No Show saat jam tutup bengkel (E5)
- Counter Call ke Kasir, penerbitan QR Gate Pass setelah lunas, validasi Gate Out Retail (wajib lunas/QR) vs Fleet (boleh keluar tanpa lunas)
- Dashboard Monitor TV 16:9 (auto refresh, bisa dibuka di beberapa layar)
- Dashboard SA interaktif (OWL) & Laporan KPI Waktu Tunggu / Waktu Layanan per SA
    """,
    "version": "16.0.1.0.0",
    "category": "Services/Workshop",
    "author": "Workshop Queue Developer",
    "website": "",
    "license": "LGPL-3",
    "depends": [
        "base",
        "mail",
        "web",
    ],
    "data": [
        "security/workshop_queue_security.xml",
        "security/ir.model.access.csv",
        "data/ir_cron_data.xml",
        "data/demo_data.xml",
        "report/workshop_queue_reports.xml",
        "views/workshop_branch_views.xml",
        "views/workshop_sa_views.xml",
        "views/workshop_idms_views.xml",
        "views/workshop_queue_views.xml",
        "views/wizard_views.xml",
        "views/tv_display_templates.xml",
        "views/gate_pass_templates.xml",
        "views/menu_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "workshop_service_queue/static/src/css/sa_dashboard.css",
            "workshop_service_queue/static/src/js/sa_dashboard.js",
            "workshop_service_queue/static/src/xml/sa_dashboard.xml",
        ],
    },
    "installable": True,
    "application": True,
    "auto_install": False,
}
