/**
 * Sri Dhanam Motors - Shared Billing Logic
 * Handles Spare Bill, Service Bill, and Vehicle Bill
 */

let availableProducts = [];
let cartItems = [];
let isBuyerTypeLocked = false;
let lockedBuyerType = "Customer";

document.addEventListener("DOMContentLoaded", () => {
    if (window.BILL_CATEGORY === "Spare Parts") {
        activeBillingCategory = "Spare Parts";
    }
    resetBuyerTypeToCustomer();
    const mobileInput = document.getElementById("cust-mobile");
    if (mobileInput) {
        updateMobileFormattedPreview(mobileInput.value);
    }
    loadProducts();
});

function resetBuyerTypeToCustomer() {
    isBuyerTypeLocked = false;
    lockedBuyerType = "Customer";
    const customerRadio = document.querySelector('input[type="radio"][name="buyer_type"][value="Customer"]');
    if (customerRadio) {
        customerRadio.checked = true;
    }
    const radios = document.querySelectorAll('input[type="radio"][name="buyer_type"]');
    radios.forEach(r => r.disabled = false);
    const lockHint = document.getElementById("buyer-type-lock-hint");
    if (lockHint) lockHint.style.display = "none";
}

function getVehicleMarginPercent() {
    if (!window.IS_VEHICLE_PAGE) return null;
    const marginInput = document.getElementById("vehicle-profit-margin");
    if (!marginInput) return null;
    const raw = marginInput.value.trim();
    if (raw === "") return null;
    const val = parseFloat(raw);
    return isNaN(val) ? null : val;
}

let vehicleMarginDebounceTimer = null;
function onVehicleProfitMarginChanged(val) {
    clearTimeout(vehicleMarginDebounceTimer);
    vehicleMarginDebounceTimer = setTimeout(() => {
        loadProducts();
        if (cartItems.length > 0) {
            recalculateCart();
        }
    }, 250);
}

function setVehicleMarginPreset(pct) {
    const marginInput = document.getElementById("vehicle-profit-margin");
    if (marginInput) {
        marginInput.value = pct;
        onVehicleProfitMarginChanged(pct);
    }
}

function updateMarginPresetButtons(margin) {
    // Presets removed, kept as no-op for backward compatibility
}

let activeFilterTab = "all";
let activeBillingCategory = "All";

function setBillingCategoryFilter(cat, btn) {
    activeBillingCategory = cat;
    document.querySelectorAll(".catalog-category-pills-bar .filter-pill").forEach(p => p.classList.remove("active"));
    if (btn) {
        btn.classList.add("active");
    } else {
        const matchingBtn = document.querySelector(`.catalog-category-pills-bar .filter-pill[data-cat="${cat}"]`);
        if (matchingBtn) matchingBtn.classList.add("active");
    }
    renderCatalogTable();
}

function updateCategoryCounts() {
    const allCount = availableProducts.length;
    const spareCount = availableProducts.filter(p => p.category === "Spare Parts").length;
    const serviceCount = availableProducts.filter(p => p.category === "Service").length;
    const vehicleCount = availableProducts.filter(p => p.category === "Vehicle Sales").length;

    const elAll = document.getElementById("count-cat-all");
    if (elAll) elAll.textContent = allCount;
    const elSpare = document.getElementById("count-cat-spare");
    if (elSpare) elSpare.textContent = spareCount;
    const elService = document.getElementById("count-cat-service");
    if (elService) elService.textContent = serviceCount;
    const elVehicle = document.getElementById("count-cat-vehicle");
    if (elVehicle) elVehicle.textContent = vehicleCount;
}

function getCategoryBadgeHtml(cat) {
    if (cat === "Spare Parts") {
        return `<span class="badge-cat badge-cat-spare" title="Spare Parts">🔩 Spare</span>`;
    } else if (cat === "Service") {
        return `<span class="badge-cat badge-cat-service" title="Service">🔧 Service</span>`;
    } else if (cat === "Vehicle Sales") {
        return `<span class="badge-cat badge-cat-vehicle" title="Vehicle Sales">🛵 Vehicle</span>`;
    }
    return cat ? `<span class="badge-cat">${cat}</span>` : "";
}

let latestProductsRequestId = 0;

async function loadProducts(vehicleTypeFilter = null) {
    const requestId = ++latestProductsRequestId;
    const buyerType = getSelectedBuyerType();
    const billCat = window.BILL_CATEGORY || "Spare Parts";

    let url = `/api/billing/products?category=All&buyer_type=${encodeURIComponent(buyerType)}&bill_category=${encodeURIComponent(billCat)}`;
    if (vehicleTypeFilter && vehicleTypeFilter !== "All") {
        url += `&vehicle_type=${encodeURIComponent(vehicleTypeFilter)}`;
    }
    if (window.IS_VEHICLE_PAGE) {
        const margin = getVehicleMarginPercent();
        if (margin !== null) {
            url += `&margin_percent=${encodeURIComponent(margin)}`;
        }
    }

    try {
        const res = await fetch(url);
        let products = await res.json();
        if (requestId !== latestProductsRequestId) {
            return;
        }

        // Enforce section filtering rules on client:
        // 1. Spare Bill: no Service, no Vehicle Sales (only Spare Parts)
        // 2. Service Bill: no Vehicle Sales (Service + Spare Parts)
        // 3. Vehicle Bill: no Service (Vehicle Sales + Spare Parts)
        if (billCat === "Spare Parts") {
            products = products.filter(p => p.category === "Spare Parts");
        } else if (billCat === "Service") {
            products = products.filter(p => p.category !== "Vehicle Sales");
        } else if (billCat === "Vehicle Sales" || window.IS_VEHICLE_PAGE) {
            products = products.filter(p => p.category !== "Service");
        }

        availableProducts = products;
        updateCategoryCounts();
        renderCatalogTable();
    } catch (e) {
        showToast("Error loading products catalog: " + e.message, "error");
    }
}

function setProductFilter(tab) {
    activeFilterTab = tab;
    const tabAll = document.getElementById("tab-filter-all");
    const tabTicked = document.getElementById("tab-filter-ticked");
    if (tabAll && tabTicked) {
        if (tab === "all") {
            tabAll.classList.add("active");
            tabTicked.classList.remove("active");
        } else {
            tabAll.classList.remove("active");
            tabTicked.classList.add("active");
        }
    }
    renderCatalogTable();
}

let searchDebounceTimer = null;
function onSearchInput(val) {
    const clearBtn = document.getElementById("search-clear");
    if (clearBtn) {
        clearBtn.style.display = val.trim().length > 0 ? "block" : "none";
    }
    clearTimeout(searchDebounceTimer);
    searchDebounceTimer = setTimeout(() => renderCatalogTable(), 80);
}

function clearCatalogSearch() {
    const searchInput = document.getElementById("catalog-search");
    if (searchInput) {
        searchInput.value = "";
    }
    const clearBtn = document.getElementById("search-clear");
    if (clearBtn) {
        clearBtn.style.display = "none";
    }
    renderCatalogTable();
}

function renderCatalogTable() {
    const tbody = document.getElementById("catalog-tbody");
    if (!tbody) return;

    const searchInput = document.getElementById("catalog-search");
    const searchTerm = (searchInput ? searchInput.value : "").trim().toLowerCase();
    const isVeh = window.IS_VEHICLE_PAGE;

    // Update badges
    const allCountElem = document.getElementById("all-products-count");
    if (allCountElem) allCountElem.textContent = availableProducts.length;

    const tickedCountElem = document.getElementById("ticked-products-count");
    if (tickedCountElem) tickedCountElem.textContent = cartItems.length;

    const badgeTextElem = document.getElementById("selected-items-badge-text");
    if (badgeTextElem) {
        badgeTextElem.textContent = `${cartItems.length} items ticked`;
    }

    // Build O(1) lookup map of cart items
    const cartMap = new Map(cartItems.map(item => [item.part_no, item]));

    // Filter products
    const filtered = availableProducts.filter(p => {
        if (activeFilterTab === "ticked" && !cartMap.has(p.part_no)) {
            return false;
        }

        // Category filter
        if (activeBillingCategory !== "All" && p.category !== activeBillingCategory) {
            return false;
        }

        if (searchTerm) {
            const matchPart = (p.part_no || "").toLowerCase().includes(searchTerm);
            const matchName = (p.name || "").toLowerCase().includes(searchTerm);
            const matchCat = (p.category || "").toLowerCase().includes(searchTerm);
            if (!matchPart && !matchName && !matchCat) {
                return false;
            }
        }

        return true;
    });

    if (filtered.length === 0) {
        const msg = activeFilterTab === "ticked"
            ? "No items ticked in bill yet. Switch to 'All' and tick items to add."
            : (searchTerm ? `No matches found for "${escapeHtml(searchTerm)}".` : "No products available in this category.");
        tbody.innerHTML = `<tr><td colspan="${isVeh ? 6 : 7}" class="text-center text-muted" style="padding: 24px;">${msg}</td></tr>`;
        return;
    }

    const fragment = document.createDocumentFragment();
    filtered.forEach(p => {
        const cartItem = cartMap.get(p.part_no);
        const isTicked = Boolean(cartItem);
        const currentQty = isTicked ? cartItem.qty : 1;
        const isOutOfStock = p.stock_qty <= 0;
        const safePartNo = escapeHtml(p.part_no);
        const safeName = escapeHtml(p.name);
        const safeHsn = escapeHtml(p.hsn);

        let stockBadgeHtml = "";
        if (isOutOfStock) {
            stockBadgeHtml = `<span class="badge-stock badge-out-stock">Out of Stock</span>`;
        } else if (p.stock_qty <= 3) {
            stockBadgeHtml = `<span class="badge-stock badge-low-stock">${p.stock_qty} (Low)</span>`;
        } else {
            stockBadgeHtml = `<span class="badge-stock badge-in-stock">${p.stock_qty} in stock</span>`;
        }

        const lineTotalText = isTicked ? formatINR(p.selling_price * currentQty) : "—";

        const tr = document.createElement("tr");
        if (isTicked) tr.classList.add("row-ticked");
        if (isOutOfStock) tr.classList.add("row-out-of-stock");

        tr.onclick = (e) => onRowClicked(p.part_no, e);

        const tickCell = `
            <td class="tick-box-cell" onclick="event.stopPropagation()">
                <input type="checkbox" class="tick-case" id="tick-${safePartNo}" 
                    ${isTicked ? "checked" : ""} 
                    ${isOutOfStock ? "disabled" : ""} 
                    onchange="onToggleTick('${safePartNo}', this.checked)"
                    title="${isOutOfStock ? 'Out of stock' : 'Tick to add to bill'}">
            </td>`;
        const qtyAndTotalCells = `
            <td class="text-center">${stockBadgeHtml}</td>
            <td class="text-right">${formatINR(p.selling_price)}</td>
            <td class="text-center" onclick="event.stopPropagation()">
                <div class="qty-stepper ${!isTicked ? 'disabled' : ''}">
                    <button type="button" class="btn-qty" onclick="stepQty('${safePartNo}', -1)" ${!isTicked || currentQty <= 1 ? "disabled" : ""}>-</button>
                    <input type="number" class="input-qty" id="qty-input-${safePartNo}" value="${currentQty}" min="1" max="${p.stock_qty}" ${!isTicked ? "disabled" : ""} onchange="onQtyInputChange('${safePartNo}', this.value)">
                    <button type="button" class="btn-qty" onclick="stepQty('${safePartNo}', 1)" ${!isTicked || currentQty >= p.stock_qty ? "disabled" : ""}>+</button>
                </div>
            </td>
            <td class="text-right" style="font-weight: 700; color: ${isTicked ? 'var(--brand-green)' : 'inherit'};">${lineTotalText}</td>`;

        if (isVeh) {
            tr.innerHTML = tickCell + `
                <td>
                    <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
                        <strong style="font-size: 1.05rem;">${safeName}</strong>
                        ${getCategoryBadgeHtml(p.category)}
                    </div>
                    ${p.part_no && p.part_no !== p.name ? `<div style="font-size: 11px; color: #64748b; margin-top: 2px;">${safePartNo} | GST: ${p.gst_percent}%</div>` : ""}
                </td>` + qtyAndTotalCells;
        } else {
            tr.innerHTML = tickCell + `
                <td><strong style="color: #1e293b;">${safePartNo}</strong></td>
                <td>
                    <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
                        <strong>${safeName}</strong>
                        ${getCategoryBadgeHtml(p.category)}
                    </div>
                    ${p.hsn ? `<div style="font-size: 11px; color: #64748b; margin-top: 2px;">HSN: ${safeHsn} | GST: ${p.gst_percent}%</div>` : `<div style="font-size: 11px; color: #64748b; margin-top: 2px;">GST: ${p.gst_percent}%</div>`}
                </td>` + qtyAndTotalCells;
        }

        fragment.appendChild(tr);
    });
    tbody.innerHTML = "";
    tbody.appendChild(fragment);
}

function onRowClicked(partNo, evt) {
    if (evt.target.tagName === "INPUT" || evt.target.tagName === "BUTTON") {
        return;
    }
    const prod = availableProducts.find(p => p.part_no === partNo);
    if (!prod || prod.stock_qty <= 0) return;

    const isTicked = cartItems.some(i => i.part_no === partNo);
    onToggleTick(partNo, !isTicked);
}

function onToggleTick(partNo, isChecked) {
    const prod = availableProducts.find(p => p.part_no === partNo);
    if (!prod) return;

    if (isChecked) {
        const billCat = window.BILL_CATEGORY || "Spare Parts";
        if (billCat === "Spare Parts" && prod.category !== "Spare Parts") {
            showToast("Spare bills can only contain Spare Parts.", "error");
            renderCatalogTable();
            return;
        }
        if (billCat === "Service" && prod.category === "Vehicle Sales") {
            showToast("Service bills cannot contain Vehicle Sales items.", "error");
            renderCatalogTable();
            return;
        }
        if ((billCat === "Vehicle Sales" || window.IS_VEHICLE_PAGE) && prod.category === "Service") {
            showToast("Vehicle bills cannot contain Service items.", "error");
            renderCatalogTable();
            return;
        }

        if (prod.stock_qty <= 0) {
            showToast(`'${prod.name}' is OUT OF STOCK!`, "error");
            renderCatalogTable();
            return;
        }

        if (!cartItems.some(i => i.part_no === partNo)) {
            const activeBuyerType = getSelectedBuyerType();
            cartItems.push({
                part_no: prod.part_no,
                product_name: prod.name,
                cost_price: prod.cost_price,
                selling_price: prod.selling_price,
                buyer_type: activeBuyerType,
                gst_percent: prod.gst_percent,
                category: prod.category || "",
                vehicle_type: prod.vehicle_type || "",
                qty: 1
            });
            showToast(`Added '${prod.name}' to bill`, "success");
        }

        if (!isBuyerTypeLocked) {
            lockBuyerType();
        }
    } else {
        const idx = cartItems.findIndex(i => i.part_no === partNo);
        if (idx > -1) {
            cartItems.splice(idx, 1);
            showToast(`Removed '${prod.name}' from bill`, "info");
        }

        if (cartItems.length === 0) {
            unlockBuyerType();
        }
    }

    renderCatalogTable();
    recalculateCart();
}

function stepQty(partNo, delta) {
    const prod = availableProducts.find(p => p.part_no === partNo);
    const cartItem = cartItems.find(i => i.part_no === partNo);
    if (!prod || !cartItem) return;

    let newQty = cartItem.qty + delta;
    if (newQty < 1) newQty = 1;
    if (newQty > prod.stock_qty) {
        showToast(`Cannot exceed available stock of ${prod.stock_qty}`, "warning");
        newQty = prod.stock_qty;
    }

    cartItem.qty = newQty;
    renderCatalogTable();
    recalculateCart();
}

function onQtyInputChange(partNo, val) {
    const prod = availableProducts.find(p => p.part_no === partNo);
    const cartItem = cartItems.find(i => i.part_no === partNo);
    if (!prod || !cartItem) return;

    let parsed = parseInt(val) || 1;
    if (parsed < 1) parsed = 1;
    if (parsed > prod.stock_qty) {
        showToast(`Cannot exceed available stock of ${prod.stock_qty}`, "warning");
        parsed = prod.stock_qty;
    }

    cartItem.qty = parsed;
    renderCatalogTable();
    recalculateCart();
}

function getSelectedBuyerType() {
    if (isBuyerTypeLocked) return lockedBuyerType;
    const selected = document.querySelector('input[name="buyer_type"]:checked');
    if (selected) return selected.value;
    const hidden = document.querySelector('input[name="buyer_type"]');
    return hidden ? hidden.value : "Customer";
}

function onBuyerTypeChanged(newType) {
    if (isBuyerTypeLocked) return;
    lockedBuyerType = newType || getSelectedBuyerType();
    loadProducts();
    if (cartItems.length > 0) {
        recalculateCart();
    }
}

function onGstModeChanged() {
    recalculateCart();
}

function onVehicleTypeFilter(vehicleType) {
    renderCatalogTable();
}

function lockBuyerType() {
    const selected = document.querySelector('input[name="buyer_type"]:checked');
    const hidden = document.querySelector('input[name="buyer_type"]');
    lockedBuyerType = selected ? selected.value : (hidden ? hidden.value : "Customer");
    isBuyerTypeLocked = true;

    const radios = document.querySelectorAll('input[type="radio"][name="buyer_type"]');
    radios.forEach(r => r.disabled = true);

    const lockHint = document.getElementById("buyer-type-lock-hint");
    if (lockHint) lockHint.style.display = "block";
}

function unlockBuyerType() {
    isBuyerTypeLocked = false;
    const radios = document.querySelectorAll('input[type="radio"][name="buyer_type"]');
    radios.forEach(r => r.disabled = false);

    const selected = document.querySelector('input[name="buyer_type"]:checked');
    const hidden = document.querySelector('input[name="buyer_type"]');
    lockedBuyerType = selected ? selected.value : (hidden ? hidden.value : "Customer");

    const lockHint = document.getElementById("buyer-type-lock-hint");
    if (lockHint) lockHint.style.display = "none";
}

function removeCartItem(index) {
    cartItems.splice(index, 1);
    if (cartItems.length === 0) {
        unlockBuyerType();
    }
    renderCatalogTable();
    recalculateCart();
}

function clearCart() {
    cartItems = [];
    unlockBuyerType();
    renderCatalogTable();
    recalculateCart();
}

let pendingCalcPromise = null;
let latestCalcRequestId = 0;
let labourDebounceTimer = null;

function isServiceBill() {
    return (window.BILL_CATEGORY || "") === "Service";
}

function getLabourCharge() {
    if (!isServiceBill()) return 0;
    const input = document.getElementById("labour-charge");
    if (!input) return 0;
    const raw = String(input.value || "").trim();
    if (raw === "") return 0;
    const val = parseFloat(raw);
    if (isNaN(val) || val < 0) return 0;
    return Math.round(val * 100) / 100;
}

function getLabourDescription() {
    if (!isServiceBill()) return "";
    const input = document.getElementById("labour-description");
    return input ? input.value.trim() : "";
}

function updateLabourGstHint(gstMode) {
    if (!isServiceBill()) return;
    const hint = document.getElementById("labour-gst-hint");
    if (!hint) return;
    const isGst = String(gstMode || "").toLowerCase().includes("with gst");
    const rate = typeof window.LABOUR_GST_PERCENT === "number" ? window.LABOUR_GST_PERCENT : 18;
    hint.textContent = isGst
        ? `Optional manual labour/service fee — GST @ ${rate}% applies in With GST mode`
        : "Optional manual labour/service fee — No GST applied in Without GST mode";
}

function onLabourChargeInput(input) {
    if (!input) return;
    if (input.value !== "" && parseFloat(input.value) < 0) {
        input.value = "0";
        showToast("Labour charge cannot be negative", "warning");
    }
    clearTimeout(labourDebounceTimer);
    labourDebounceTimer = setTimeout(() => recalculateCart(), 120);
}

function onLabourChargeBlur(input) {
    if (!input) return;
    const val = getLabourCharge();
    input.value = val.toFixed(2);
    recalculateCart();
}

function updateServiceSummaryRows(totals, gstMode) {
    if (!isServiceBill()) return;
    const itemsRow = document.getElementById("summary-items-row");
    const labourRow = document.getElementById("summary-labour-row");
    const itemsVal = document.getElementById("tot-items-subtotal");
    const labourVal = document.getElementById("tot-labour");
    const subtotalLabel = document.getElementById("tot-subtotal-label");

    const labourAmt = totals ? Number(totals.labour_charge || 0) : 0;
    const itemsAmt = totals ? Number(totals.items_base_total || 0) : 0;
    const isGst = String(gstMode || "").toLowerCase().includes("with gst");

    if (labourAmt > 0) {
        if (itemsRow) itemsRow.style.display = itemsAmt > 0 ? "flex" : "none";
        if (labourRow) labourRow.style.display = "flex";
        if (itemsVal) itemsVal.textContent = formatINR(itemsAmt);
        if (labourVal) labourVal.textContent = formatINR(labourAmt);
        if (subtotalLabel) subtotalLabel.textContent = isGst ? "Taxable Value:" : "Subtotal:";
    } else {
        if (itemsRow) itemsRow.style.display = "none";
        if (labourRow) labourRow.style.display = "none";
        if (itemsVal) itemsVal.textContent = "₹ 0.00";
        if (labourVal) labourVal.textContent = "₹ 0.00";
        if (subtotalLabel) subtotalLabel.textContent = "Subtotal:";
    }
}

async function recalculateCart() {
    const requestId = ++latestCalcRequestId;
    const tbody = document.getElementById("cart-tbody");
    const countBadge = document.getElementById("cart-item-count");
    countBadge.textContent = cartItems.length;

    const gstModeElem = document.getElementById("gst-mode");
    const gstMode = gstModeElem ? gstModeElem.value : "With GST (Tax Invoice)";
    const labourCharge = getLabourCharge();
    const labourDescription = getLabourDescription();
    updateLabourGstHint(gstMode);

    const hasLabourOnly = isServiceBill() && labourCharge > 0;
    if (cartItems.length === 0 && !hasLabourOnly) {
        tbody.innerHTML = `<tr class="empty-row"><td colspan="${window.IS_VEHICLE_PAGE ? 9 : 10}" class="text-center text-muted">No items ticked yet. Tick products above to add to bill.</td></tr>`;
        document.getElementById("tot-subtotal").textContent = "₹ 0.00";
        document.getElementById("tot-gst").textContent = "₹ 0.00";
        document.getElementById("tot-grand").textContent = "₹ 0.00";
        updateServiceSummaryRows(null, gstMode);
        window.currentCartCalculated = null;
        pendingCalcPromise = null;
        return;
    }

    const buyerType = getSelectedBuyerType();
    const marginPercent = getVehicleMarginPercent();

    const payload = {
        category: window.BILL_CATEGORY || "Spare Parts",
        items: cartItems,
        buyer_type: buyerType,
        gst_mode: gstMode
    };
    if (isServiceBill()) {
        payload.labour_charge = labourCharge;
        payload.labour_description = labourDescription;
    }
    if (marginPercent !== null) {
        payload.margin_percent = marginPercent;
    }

    const runCalc = async () => {
        try {
            const res = await fetch("/api/billing/calculate", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });

            const data = await res.json();
            if (!res.ok) {
                showToast(data.detail || "Error calculating totals", "error");
                return;
            }
            if (requestId !== latestCalcRequestId) {
                return;
            }
            if (data.items.length === 0 && hasLabourOnly) {
                tbody.innerHTML = `<tr class="empty-row"><td colspan="10" class="text-center text-muted">Labour-only service bill (no spare parts selected).</td></tr>`;
            } else {
                renderCartRows(data.items);
            }

            updateServiceSummaryRows(data.totals, gstMode);
            document.getElementById("tot-subtotal").textContent = formatINR(data.totals.base_total);
            document.getElementById("tot-gst").textContent = formatINR(data.totals.gst_amount);
            document.getElementById("tot-grand").textContent = formatINR(data.totals.grand_total);

            window.currentCartCalculated = data;
        } catch (e) {
            showToast("Error calculating cart totals: " + e.message, "error");
        }
    };

    pendingCalcPromise = runCalc();
    await pendingCalcPromise;
}

function renderCartRows(items) {
    const tbody = document.getElementById("cart-tbody");
    const isVeh = window.IS_VEHICLE_PAGE;
    const fragment = document.createDocumentFragment();

    items.forEach((item, idx) => {
        const tr = document.createElement("tr");
        const safeName = escapeHtml(item.product_name);
        const safePart = escapeHtml(item.part_no);

        tr.innerHTML = `
            <td class="text-center"><strong>${idx + 1}</strong></td>
            ${isVeh ? "" : `<td><strong>${safePart}</strong></td>`}
            <td>
                ${isVeh ? `<strong>${safeName}</strong>` : safeName}
                ${getCategoryBadgeHtml(item.category)}
            </td>
            <td class="text-right">${formatINR(item.unit_price)}</td>
            <td class="text-center"><strong>${item.qty}</strong></td>
            <td class="text-right">${formatINR(item.subtotal)}</td>
            <td class="text-center">${item.gst_percent}%</td>
            <td class="text-right">${formatINR(item.gst_amount)}</td>
            <td class="text-right"><strong>${formatINR(item.total)}</strong></td>
            <td class="text-center">
                <button type="button" class="btn btn-xs btn-outline-danger" onclick="removeCartItem(${idx})">🗑️</button>
            </td>
        `;
        fragment.appendChild(tr);
    });

    tbody.innerHTML = "";
    tbody.appendChild(fragment);
}

function extractTenDigitMobile(raw) {
    const digits = String(raw || "").replace(/\D/g, "");
    if (digits.length === 12 && digits.startsWith("91")) {
        return digits.slice(2);
    }
    if (digits.length === 11 && digits.startsWith("0")) {
        return digits.slice(1);
    }
    return digits.slice(0, 10);
}

function formatIndianMobile(tenDigits) {
    return `+91${tenDigits}`;
}

function getWhatsAppPhone(mobileValue) {
    const digits = String(mobileValue || "").replace(/\D/g, "");
    if (digits.length === 12 && digits.startsWith("91")) {
        return digits;
    }
    if (digits.length === 10) {
        return `91${digits}`;
    }
    return "";
}

function updateMobileFormattedPreview(rawValue) {
    const hint = document.getElementById("cust-mobile-formatted");
    if (!hint) return;
    const digits = String(rawValue || "").replace(/\D/g, "");
    if (digits.length === 10) {
        hint.innerHTML = `Formatted: <span class="mobile-formatted-preview">${escapeHtml(formatIndianMobile(digits))}</span>`;
    } else if (digits.length > 0) {
        hint.textContent = `Enter 10 digits (${digits.length}/10) — will format as +91XXXXXXXXXX`;
    } else {
        hint.textContent = "Enter 10 digits (auto-formatted as +91XXXXXXXXXX)";
    }
}

function setMobileErrorState(input, isInvalid) {
    if (!input) return;
    input.classList.toggle("user-invalid-fallback", isInvalid);
    input.setAttribute("aria-invalid", isInvalid ? "true" : "false");
    const errorId = input.dataset ? input.dataset.error : "";
    if (errorId) {
        const ids = (input.getAttribute("aria-describedby") || "")
            .split(/\s+/)
            .filter(id => id && id !== errorId);
        if (isInvalid) ids.push(errorId);
        if (ids.length) input.setAttribute("aria-describedby", ids.join(" "));
        else input.removeAttribute("aria-describedby");
    }
}

function onMobileInput(input) {
    if (!input) return;
    const digits = String(input.value || "").replace(/\D/g, "").slice(0, 10);
    if (input.value !== digits) {
        input.value = digits;
    }
    updateMobileFormattedPreview(digits);
    // Clear error state while editing or once 10 digits are entered
    if (digits.length === 10 || input.classList.contains("user-invalid-fallback")) {
        setMobileErrorState(input, false);
    }
}

function onMobilePaste(evt, input) {
    if (!input || !evt || !evt.clipboardData) return;
    const pasted = evt.clipboardData.getData("text");
    if (!pasted) return;
    evt.preventDefault();
    const digits = extractTenDigitMobile(pasted);
    input.value = digits;
    onMobileInput(input);
}

function onMobileBlur(input) {
    if (!input) return;
    const digits = String(input.value || "").replace(/\D/g, "");
    if (digits.length > 0 && digits.length !== 10) {
        setMobileErrorState(input, true);
    } else if (digits.length === 10) {
        setMobileErrorState(input, false);
    }
}

function validateCustomerInputs() {
    const name = document.getElementById("cust-name").value.trim();
    const mobileInput = document.getElementById("cust-mobile");
    const mobile = mobileInput ? mobileInput.value.trim() : "";
    const gstin = document.getElementById("cust-gstin").value.trim().toUpperCase();

    if (!name) {
        showToast("Customer / Dealer Name is required", "error");
        document.getElementById("cust-name").focus();
        return null;
    }

    if (!/^\d{10}$/.test(mobile)) {
        setMobileErrorState(mobileInput, true);
        showToast("Please enter a valid 10-digit mobile number", "error");
        if (mobileInput) mobileInput.focus();
        return null;
    }
    setMobileErrorState(mobileInput, false);

    if (gstin && gstin.length !== 15) {
        showToast("GSTIN must be 15 characters if provided", "warning");
    }

    if (window.IS_VEHICLE_PAGE) {
        const marginInput = document.getElementById("vehicle-profit-margin");
        if (!marginInput || marginInput.value.trim() === "") {
            showToast("Profit margin (%) is required", "error");
            if (marginInput) marginInput.focus();
            return null;
        }
        const mVal = parseFloat(marginInput.value);
        if (isNaN(mVal) || mVal < 0) {
            showToast("Please enter a valid profit margin (%)", "error");
            if (marginInput) marginInput.focus();
            return null;
        }
    }

    const labourInput = document.getElementById("labour-charge");
    if (isServiceBill() && labourInput && labourInput.value.trim() !== "") {
        const lVal = parseFloat(labourInput.value);
        if (isNaN(lVal) || lVal < 0) {
            showToast("Labour charge must be 0 or greater", "error");
            labourInput.focus();
            return null;
        }
    }

    const labourCharge = getLabourCharge();
    if (cartItems.length === 0 && !(isServiceBill() && labourCharge > 0)) {
        showToast(
            isServiceBill()
                ? "Please add at least one product or enter a labour charge."
                : "Cart is empty. Please add at least one product.",
            "error"
        );
        return null;
    }

    const billCat = window.BILL_CATEGORY || "Spare Parts";
    for (const item of cartItems) {
        if (billCat === "Spare Parts" && item.category !== "Spare Parts") {
            showToast("Spare bills can only contain Spare Parts.", "error");
            return null;
        }
        if (billCat === "Service" && item.category === "Vehicle Sales") {
            showToast("Service bills cannot contain Vehicle Sales items.", "error");
            return null;
        }
        if ((billCat === "Vehicle Sales" || window.IS_VEHICLE_PAGE) && item.category === "Service") {
            showToast("Vehicle bills cannot contain Service items.", "error");
            return null;
        }
    }

    return {
        customer_name: name,
        mobile: formatIndianMobile(mobile),
        address: document.getElementById("cust-address").value.trim(),
        gstin: gstin
    };
}

async function submitBillingInvoice(mode) {
    const cust = validateCustomerInputs();
    if (!cust) return;

    if (pendingCalcPromise) {
        await pendingCalcPromise;
    }
    if (!window.currentCartCalculated || !window.currentCartCalculated.items) {
        await recalculateCart();
    }
    if (!window.currentCartCalculated || !window.currentCartCalculated.items) {
        showToast("Unable to calculate cart items. Please try again.", "error");
        return;
    }

    const gstModeElem = document.getElementById("gst-mode");
    const gstMode = gstModeElem ? gstModeElem.value : "With GST (Tax Invoice)";
    const marginPercent = getVehicleMarginPercent();

    const payload = {
        category: window.BILL_CATEGORY || "Spare Parts",
        buyer_type: getSelectedBuyerType(),
        gst_mode: gstMode,
        margin_percent: marginPercent,
        customer_name: cust.customer_name,
        mobile: cust.mobile,
        address: cust.address,
        gstin: cust.gstin,
        items: window.currentCartCalculated.items.map(i => ({
            part_no: i.part_no,
            product_name: i.product_name,
            price: i.unit_price,
            qty: i.qty,
            subtotal: i.subtotal,
            gst_percent: i.gst_percent,
            gst_amount: i.gst_amount,
            total: i.total
        }))
    };
    if (isServiceBill()) {
        payload.labour_charge = getLabourCharge();
        payload.labour_description = getLabourDescription();
    }

    showToast(
        mode === "whatsapp" ? "Saving invoice for WhatsApp..." : "Saving invoice and updating inventory...",
        "info"
    );

    try {
        const res = await fetch("/api/billing/save", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });

        const data = await res.json();
        if (res.ok && data.success) {
            if (mode === "whatsapp") {
                const waPhone = getWhatsAppPhone(data.mobile || cust.mobile);
                if (!waPhone) {
                    showToast("Bill saved, but mobile number is invalid for WhatsApp.", "warning");
                } else {
                    showToast("Bill saved! Opening WhatsApp...", "success");
                    const msg = `Hello ${data.customer_name},\nThank you for shopping at Sri Dhanam Motors!\nInvoice No: ${data.invoice_no}\nGrand Total: ₹ ${data.grand_total.toFixed(2)}\nVisit us again!`;
                    const waUrl = `https://wa.me/${waPhone}?text=${encodeURIComponent(msg)}`;
                    window.open(waUrl, "_blank");
                }
            } else {
                showToast(`Invoice ${data.invoice_no} saved! Opening print dialog...`, "success");
                printUrlSilently(`/invoice/${encodeURIComponent(data.invoice_no)}/print`);
            }
            resetForm(false);
            refreshNextInvoiceNo();
            loadProducts();
        } else {
            let errText = "Error saving invoice";
            if (typeof data.detail === "string") {
                errText = data.detail;
            } else if (Array.isArray(data.detail)) {
                errText = data.detail.map(e => e.msg).join(", ");
            }
            showToast("Failed to save: " + errText, "error");
            loadProducts();
        }
    } catch (e) {
        showToast("Save error: " + e.message, "error");
    }
}

function saveAndPrint() {
    return submitBillingInvoice("print");
}

function saveAndShareWhatsApp() {
    return submitBillingInvoice("whatsapp");
}

async function printEstimate() {
    const labourCharge = getLabourCharge();
    if (cartItems.length === 0 && !(isServiceBill() && labourCharge > 0)) {
        showToast(
            isServiceBill()
                ? "Add items or enter a labour charge to print estimate."
                : "Cart is empty. Add items to print estimate.",
            "warning"
        );
        return;
    }

    if (pendingCalcPromise) {
        await pendingCalcPromise;
    }
    if (!window.currentCartCalculated || !window.currentCartCalculated.items) {
        await recalculateCart();
    }

    const name = document.getElementById("cust-name").value.trim() || "Customer";
    const rawMobile = document.getElementById("cust-mobile").value.trim();
    const mobile = /^\d{10}$/.test(rawMobile) ? formatIndianMobile(rawMobile) : rawMobile;
    const address = document.getElementById("cust-address").value.trim();
    const gstin = document.getElementById("cust-gstin").value.trim();
    const gstModeElem = document.getElementById("gst-mode");
    const gstMode = gstModeElem ? gstModeElem.value : "With GST (Tax Invoice)";

    const payload = {
        category: window.BILL_CATEGORY || "Spare Parts",
        gst_mode: gstMode,
        customer_name: name,
        mobile: mobile,
        address: address,
        gstin: gstin,
        invoice_no: "ESTIMATE-" + Date.now().toString().slice(-4),
        items: window.currentCartCalculated ? window.currentCartCalculated.items : [],
        totals: window.currentCartCalculated ? window.currentCartCalculated.totals : {}
    };
    if (isServiceBill()) {
        payload.labour_charge = labourCharge;
        payload.labour_description = getLabourDescription();
    }

    showToast("Opening Estimate...", "info");

    try {
        const res = await fetch("/estimate/print", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        if (res.ok) {
            const html = await res.text();
            printHtmlSilently(html);
        } else {
            showToast("Failed to render estimate", "error");
        }
    } catch (e) {
        showToast("Error printing estimate: " + e.message, "error");
    }
}

function resetForm(reloadCatalog = true) {
    document.getElementById("cust-name").value = "";
    const mobileInput = document.getElementById("cust-mobile");
    if (mobileInput) {
        mobileInput.value = "";
        setMobileErrorState(mobileInput, false);
        updateMobileFormattedPreview("");
    }
    document.getElementById("cust-address").value = "";
    document.getElementById("cust-gstin").value = "";
    if (isServiceBill()) {
        const labourInput = document.getElementById("labour-charge");
        if (labourInput) labourInput.value = "0.00";
        const labourDesc = document.getElementById("labour-description");
        if (labourDesc) labourDesc.value = "";
    }
    if (window.IS_VEHICLE_PAGE) {
        const marginInput = document.getElementById("vehicle-profit-margin");
        if (marginInput) {
            marginInput.value = "";
        }
    }
    resetBuyerTypeToCustomer();
    clearCatalogSearch();
    activeFilterTab = "all";
    if (window.BILL_CATEGORY === "Spare Parts") {
        activeBillingCategory = "Spare Parts";
    } else {
        activeBillingCategory = "All";
    }
    document.querySelectorAll(".catalog-category-pills-bar .filter-pill").forEach(p => p.classList.remove("active"));
    const defaultPill = document.querySelector(`.catalog-category-pills-bar .filter-pill[data-cat="${activeBillingCategory}"]`);
    if (defaultPill) defaultPill.classList.add("active");

    const tabAll = document.getElementById("tab-filter-all");
    const tabTicked = document.getElementById("tab-filter-ticked");
    if (tabAll && tabTicked) {
        tabAll.classList.add("active");
        tabTicked.classList.remove("active");
    }
    clearCart();
    if (reloadCatalog) {
        loadProducts();
    }
    showToast("Form reset", "info");
}

async function refreshNextInvoiceNo() {
    const category = window.BILL_CATEGORY || "Spare Parts";
    try {
        const res = await fetch(`/api/billing/next-invoice-no?category=${encodeURIComponent(category)}`);
        const data = await res.json();
        const display = document.getElementById("bill-inv-no-display");
        if (display && data.invoice_no) {
            display.textContent = data.invoice_no;
        }
    } catch (e) {
        console.error(e);
    }
}
