# Workshop Service Queue (`workshop_service_queue`) — Odoo 16

Sistem Antrian Service Bengkel berbasis **Odoo 16**

---

## Ringkasan Fitur & Pemetaan Spesifikasi

| Area                                   | Implementasi                                                                                                                                                                                                                                                               |
| -------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Penomoran Antrian**                  | Format `B-001` (Booking) & `N-001` (Non-Booking), counter terpisah per cabang, concurrency-safe (`FOR UPDATE`), reset otomatis setiap hari pukul 00:00.                                                                                                                    |
| **Siklus Status**                      | `Check In` &rarr; `Dipanggil` &rarr; `On Progress` &rarr; `Finish` (+ `Counter Call` ke kasir & penerbitan `QR Gate Pass`) &rarr; `Gate Out`. Cabang: `Tidak Hadir` &rarr; `No Show` (jam tutup bengkel) dan `Batal`.                                                      |
| **Prioritas & SA Khusus Booking**      | Antrian Booking tampil paling atas dan diprioritaskan pada tombol **Panggil Berikutnya**. SA bertanda **Khusus Booking** (`is_booking_only`) hanya dapat memanggil Booking.                                                                                                |
| **Integrasi IDMS**                     | Connector modular mendukung **Mode Mockup (data contoh bawaan)** dan **Mode Live REST API**: Reservation Inquiry, Vehicle Info/WO (PKB terakhir), Service Queue Sync (Check-In, Assign SA, perubahan status), serta Cek PKB saat Gate Out.                                 |
| **Monitor TV (Nilai Plus)**            | Halaman display fullscreen `/workshop_queue/tv` (dan `/workshop_queue/tv/<branch_id>`), auto refresh tiap 3 detik (bisa dibuka di beberapa layar), tema dark 16:9, **hanya menampilkan nomor antrian & tujuan meja/kasir** (data IDMS tetap di backend sesuai Catatan #8). |
| **Check-In & Gate Out (Backend Odoo)** | Dilakukan langsung melalui menu **Operasional &rarr; Check-In Kendaraan** / **Check Out / Gate Out** atau tombol cepat di **Dashboard SA** (Retail wajib lunas / token QR; Fleet boleh keluar tanpa lunas).                                                                |
| **Dashboard SA (OWL)**                 | Client action interaktif di backend Odoo untuk Panggil Berikutnya, Panggil Ulang, Mulai Layani, Tidak Hadir, Finish, Counter Call, Tandai Lunas & QR, Transfer SA, dan ringkasan KPI harian.                                                                               |

---
