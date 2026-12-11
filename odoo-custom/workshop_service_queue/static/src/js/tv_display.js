(function () {
    "use strict";

    const root = document.getElementById("wsq-tv-root");
    if (!root) return;

    const branchId = root.dataset.branchId ? parseInt(root.dataset.branchId, 10) : null;
    const $ = (id) => document.getElementById(id);

    // State suara & antrian FIFO (Edge Case E10: panggilan bersamaan diputar berurutan)
    let audioEnabled = false;
    let initialSyncDone = false;
    let isSpeaking = false;
    let audioCtx = null;
    const seenCallKeys = new Set();
    const voiceQueue = [];

    function esc(str) {
        return String(str || "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function updateClock() {
        const now = new Date();
        const pad = (n) => String(n).padStart(2, "0");
        const elClock = $("tv-clock");
        if (elClock) {
            elClock.textContent = `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
        }
        const elDate = $("tv-date");
        if (elDate && (!elDate.textContent || elDate.textContent === "-")) {
            elDate.textContent = now.toLocaleDateString("id-ID", {
                day: "2-digit",
                month: "long",
                year: "numeric",
            });
        }
    }

    // Nada pembuka ding-dong (Web Audio API)
    function playChime() {
        return new Promise((resolve) => {
            try {
                const AC = window.AudioContext || window.webkitAudioContext;
                if (!AC) return resolve();
                if (!audioCtx) audioCtx = new AC();
                if (audioCtx.state === "suspended") audioCtx.resume();
                const now = audioCtx.currentTime;
                [
                    { freq: 880, start: 0, dur: 0.22 },
                    { freq: 659.25, start: 0.24, dur: 0.36 },
                ].forEach((n) => {
                    const osc = audioCtx.createOscillator();
                    const gain = audioCtx.createGain();
                    osc.type = "sine";
                    osc.frequency.setValueAtTime(n.freq, now + n.start);
                    gain.gain.setValueAtTime(0.001, now + n.start);
                    gain.gain.exponentialRampToValueAtTime(0.25, now + n.start + 0.03);
                    gain.gain.exponentialRampToValueAtTime(0.001, now + n.start + n.dur);
                    osc.connect(gain);
                    gain.connect(audioCtx.destination);
                    osc.start(now + n.start);
                    osc.stop(now + n.start + n.dur + 0.02);
                });
                setTimeout(resolve, 640);
            } catch (_e) {
                resolve();
            }
        });
    }

    // Pengumuman suara Bahasa Indonesia (Web Speech API)
    function speakIndonesian(text) {
        return new Promise((resolve) => {
            if (!("speechSynthesis" in window) || !text) return resolve();
            try {
                window.speechSynthesis.cancel();
                const utter = new SpeechSynthesisUtterance(text);
                utter.lang = "id-ID";
                utter.rate = 0.92;
                utter.pitch = 1.0;
                utter.volume = 1.0;
                const voices = window.speechSynthesis.getVoices() || [];
                const idVoice =
                    voices.find((v) => v.lang && v.lang.toLowerCase() === "id-id") ||
                    voices.find((v) => v.lang && v.lang.toLowerCase().startsWith("id"));
                if (idVoice) utter.voice = idVoice;

                let done = false;
                const finish = () => {
                    if (!done) {
                        done = true;
                        resolve();
                    }
                };
                utter.onend = finish;
                utter.onerror = finish;
                setTimeout(finish, 12000);
                window.speechSynthesis.speak(utter);
            } catch (_e) {
                resolve();
            }
        });
    }

    function renderHero(cur) {
        if (!cur) return;
        const hero = $("tv-hero-card");
        hero.classList.remove("type-booking", "type-cashier");
        $("tv-hero-number").textContent = cur.queue_number;
        const elPlate = $("tv-hero-plate");
        if (elPlate) elPlate.textContent = cur.license_plate || "-";
        $("tv-hero-target").textContent = (cur.counter_name || "-").toUpperCase();
        if (cur.counter_name === "KASIR") {
            hero.classList.add("type-cashier");
            $("tv-hero-badge").textContent = "PANGGILAN KASIR";
        } else if (cur.queue_type === "booking") {
            hero.classList.add("type-booking");
            $("tv-hero-badge").textContent = "SEDANG DIPANGGIL - BOOKING";
        } else {
            $("tv-hero-badge").textContent = "SEDANG DIPANGGIL - NON-BOOKING";
        }
    }

    async function processVoiceQueue() {
        if (isSpeaking || !voiceQueue.length) return;
        isSpeaking = true;
        const hero = $("tv-hero-card");
        const statusEl = $("tv-voice-status");
        while (voiceQueue.length) {
            const ev = voiceQueue.shift();
            renderHero(ev);
            if (audioEnabled && ev.spoken_text) {
                hero.classList.add("is-speaking");
                if (statusEl) statusEl.style.display = "inline-block";
                await playChime();
                await speakIndonesian(ev.spoken_text);
                hero.classList.remove("is-speaking");
                if (statusEl) statusEl.style.display = "none";
                await new Promise((r) => setTimeout(r, 350));
            }
        }
        isSpeaking = false;
    }

    function setAudioEnabled(val) {
        audioEnabled = val;
        const btn = $("btn-tv-audio");
        if (btn) {
            btn.classList.toggle("active", audioEnabled);
            btn.textContent = audioEnabled ? "Suara Aktif" : "Aktifkan Suara";
        }
    }

    function renderCalled(el, items) {
        el.innerHTML = items.length
            ? items
                  .map(
                      (i) => `<div class="wsq-called-card">
                          <div>
                              <div class="wsq-called-num">${esc(i.queue_number)}</div>
                              <div class="wsq-called-plate">${esc(i.license_plate)}</div>
                          </div>
                          <span class="wsq-called-counter">${esc(i.counter_name || "SA")}</span>
                      </div>`
                  )
                  .join("")
            : '<div class="wsq-empty">-</div>';
    }

    function renderWaiting(el, items) {
        el.innerHTML = items.length
            ? items
                  .map(
                      (i) => `<div class="wsq-wait-tile ${i.state === "absent" ? "is-absent" : ""}">
                          <div>${esc(i.queue_number)}</div>
                          <div class="wsq-wait-plate">${esc(i.license_plate)}</div>
                          ${i.state === "absent" ? '<small>TIDAK HADIR</small>' : ""}
                      </div>`
                  )
                  .join("")
            : '<div class="wsq-empty">Tidak ada antrian</div>';
    }

    function render(data) {
        if (!data || data.error) return;

        $("tv-branch-name").textContent = data.branch.name;
        $("tv-date").textContent = data.queue_date;

        // Antrian suara FIFO untuk panggilan baru (E10)
        const events = data.voice_events || [];
        if (!initialSyncDone) {
            initialSyncDone = true;
            events.forEach((ev) => seenCallKeys.add(ev.call_key));
            if (data.current_call) renderHero(data.current_call);
        } else {
            let added = false;
            events.forEach((ev) => {
                if (ev.call_key && !seenCallKeys.has(ev.call_key)) {
                    seenCallKeys.add(ev.call_key);
                    voiceQueue.push(ev);
                    added = true;
                }
            });
            if (added) processVoiceQueue();
            else if (!isSpeaking && data.current_call) renderHero(data.current_call);
        }

        // Booking & Non-Booking
        $("tv-booking-count").textContent = data.booking_waiting.length;
        renderCalled($("tv-booking-called"), data.booking_called);
        renderWaiting($("tv-booking-waiting"), data.booking_waiting);

        $("tv-nonbooking-count").textContent = data.non_booking_waiting.length;
        renderCalled($("tv-nonbooking-called"), data.non_booking_called);
        renderWaiting($("tv-nonbooking-waiting"), data.non_booking_waiting);

        // Kasir
        $("tv-cashier-count").textContent = data.cashier_calls.length;
        $("tv-cashier-list").innerHTML = data.cashier_calls.length
            ? data.cashier_calls
                  .map((c) => `<span class="wsq-chip">${esc(c.queue_number)} (${esc(c.license_plate)})</span>`)
                  .join("")
            : '<div class="wsq-empty">-</div>';

        // Riwayat
        $("tv-history-list").innerHTML = data.recent_calls.length
            ? data.recent_calls
                  .map(
                      (h) => `<div class="wsq-history-row">
                          <span>
                              <strong class="${h.queue_type === "booking" ? "wsq-text-booking" : "wsq-text-nonbooking"}">${esc(h.queue_number)}</strong>
                              <span class="wsq-history-plate">${esc(h.license_plate)}</span>
                          </span>
                          <span>${esc(h.counter_name)}</span>
                      </div>`
                  )
                  .join("")
            : '<div class="wsq-empty">Belum ada panggilan</div>';

        $("tv-stat-total").textContent = data.summary.total_today;
        $("tv-stat-progress").textContent = data.summary.in_progress;
    }

    async function poll() {
        try {
            const resp = await fetch("/workshop_queue/tv/data", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ jsonrpc: "2.0", method: "call", params: { branch_id: branchId } }),
            });
            const json = await resp.json();
            render(json.result);
        } catch (_e) {
            // abaikan, coba lagi di polling berikutnya
        }
    }

    const btnAudio = $("btn-tv-audio");
    if (btnAudio) {
        btnAudio.addEventListener("click", async () => {
            setAudioEnabled(!audioEnabled);
            if (audioEnabled) {
                await playChime();
            } else if ("speechSynthesis" in window) {
                window.speechSynthesis.cancel();
            }
        });
    }

    const btnTest = $("btn-tv-test-voice");
    if (btnTest) {
        btnTest.addEventListener("click", () => {
            if (!audioEnabled) setAudioEnabled(true);
            voiceQueue.push({
                queue_number: "B-003",
                license_plate: "B 1234 XYZ",
                queue_type: "booking",
                counter_name: "Meja 2",
                spoken_text: "Nomor antrian B 3, kendaraan B, 1 2 3 4, X Y Z, silakan menuju Meja 2",
            });
            processVoiceQueue();
        });
    }

    if ("speechSynthesis" in window) {
        window.speechSynthesis.getVoices();
        window.speechSynthesis.onvoiceschanged = () => window.speechSynthesis.getVoices();
    }

    updateClock();
    setInterval(updateClock, 1000);
    poll();
    setInterval(poll, 2500);
})();
