/**
 * Sri Dhanam Motors - Battery Serial & Barcode Handling
 */

let lastGeneratedBattery = null;

async function generateBattery() {
    const bType = document.getElementById("battery-type").value;
    const voltage = parseFloat(document.getElementById("battery-voltage").value);
    const ah = parseFloat(document.getElementById("battery-ah").value);
    const createProd = document.getElementById("battery-create-product").checked;

    if (isNaN(voltage) || voltage <= 0 || isNaN(ah) || ah <= 0) {
        showToast("Please enter valid Voltage and Ah numbers", "warning");
        return;
    }

    showToast("Generating Battery Serial & Barcode...", "info");

    try {
        const res = await fetch("/api/batteries/generate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                type: bType,
                voltage: voltage,
                ah: ah,
                create_product: createProd
            })
        });

        const data = await res.json();
        if (data.success) {
            lastGeneratedBattery = data;
            showToast(`Generated serial: ${data.serial}`, "success");

            // Display in Preview Card
            document.getElementById("res-serial-badge").textContent = data.serial;
            document.getElementById("res-spec-line").textContent = `${data.type} ${data.voltage}V ${data.ah}Ah`;
            const qrImg = document.getElementById("res-qr-img");
            if (qrImg) {
                if (data.qr_base64) {
                    qrImg.src = `data:image/png;base64,${data.qr_base64}`;
                    qrImg.style.display = "block";
                } else {
                    qrImg.style.display = "none";
                }
            }
            const bcImg = document.getElementById("res-bc-img");
            if (bcImg) {
                bcImg.src = `data:image/png;base64,${data.barcode_base64}`;
            }
            document.getElementById("battery-result-card").style.display = "block";

            // Update Next Projected Serial badge
            const num = parseInt(data.serial.replace("SDM", "")) + 1;
            document.getElementById("next-serial-badge").textContent = `SDM${String(num).padStart(4, "0")}`;

            // Refresh table dynamically
            prependBatteryRow(data.battery);
        } else {
            showToast("Failed to generate battery serial", "error");
        }
    } catch (e) {
        showToast("Network error generating barcode: " + e.message, "error");
    }
}

function prependBatteryRow(b) {
    const tbody = document.getElementById("batteries-tbody");
    if (!tbody) return;

    const tr = document.createElement("tr");
    const safeSerial = escapeHtml(b.serial);
    const safeType = escapeHtml(b.type);
    tr.innerHTML = `
        <td><strong>${safeSerial}</strong></td>
        <td><span class="badge-pill">${safeType}</span></td>
        <td>${b.voltage}V</td>
        <td>${b.ah}Ah</td>
        <td>${escapeHtml(b.created_at)}</td>
        <td><span class="badge-available">Available</span></td>
        <td>
            <button type="button" class="btn btn-sm btn-outline-primary" onclick="openBatteryPrintModal('${safeSerial}', '${safeType}', ${Number(b.voltage)}, ${Number(b.ah)})">🏷️ Print</button>
        </td>
    `;

    tbody.insertBefore(tr, tbody.firstChild);
}

function printGeneratedBatteryLabel() {
    if (!lastGeneratedBattery) return;
    openBatteryPrintModal(
        lastGeneratedBattery.serial,
        lastGeneratedBattery.type,
        lastGeneratedBattery.voltage,
        lastGeneratedBattery.ah
    );
}

function openBatteryPrintModal(serial, bType, voltage, ah) {
    openUniversalLabelModal({
        type: "battery",
        serial: serial,
        battery_type: bType,
        voltage: voltage,
        ah: ah,
        copies: 1
    });
}

function filterBatteryTable(query) {
    const q = query.toLowerCase().trim();
    const rows = document.querySelectorAll("#batteries-tbody tr");
    rows.forEach(r => {
        const text = r.innerText.toLowerCase();
        r.style.display = (!q || text.includes(q)) ? "" : "none";
    });
}
