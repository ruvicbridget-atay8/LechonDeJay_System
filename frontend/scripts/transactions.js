// transactions.js: transaction list shared by Cashiers and Admins.

import * as api from "./api.js";
import { renderApprovals } from "./approvals.js";
import {
  renderTable,
  statusChip,
  openModal,
  escapeHTML,
  showAlertPopup,
  formatPhilippinesDateTime,
} from "./components.js";
import { registerDraftForm } from "./drafts.js";

const formatCurrency = (amount) =>
  `₱ ${Number(amount || 0).toLocaleString("en-PH", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;

const formatDate = (dateTime) => {
  return formatPhilippinesDateTime(dateTime);
};

const getPayment = (t) => t.paymentMethod || t.payment || t.paymentType || "—";

const getStatus = (t) => t.status || "Completed";

const getReceived = (t) =>
  Number(
    t.amountTendered ??
      t.amountReceived ??
      t.cashReceived ??
      t.amountPaid ??
      t.received ??
      0,
  );

const getChange = (t) =>
  Number(
    t.change ??
      t.changeAmount ??
      Math.max(0, getReceived(t) - Number(t.total || 0)),
  );

const getItemPrice = (item) =>
  Number(item.price ?? item.unitPrice ?? item.sellingPrice ?? 0);

const getItemTotal = (item) =>
  Number(
    item.lineTotal ??
      item.subtotal ??
      item.total ??
      getItemPrice(item) * Number(item.qty || 0),
  );

const getNetItemTotal = (item) =>
  Math.max(0, getItemTotal(item) - Number(item.voidedAmount || 0));

const getDiscountAmount = (transaction) =>
  Number(transaction.discountAmount ?? transaction.discount ?? 0);

const getDiscountLabel = (transaction) => {
  const type = String(transaction.discountType || "").trim();
  const rate = Number(transaction.discountRate || 0);

  if (!type || type.toLowerCase() === "regular") {
    return "Discount";
  }

  return rate > 0 ? `Discount (${type} - ${rate}%)` : `Discount (${type})`;
};

const printHtml = (title, body) => {
  const printWindow = window.open("", "_blank", "width=480,height=700");
  if (!printWindow) throw new Error("Allow pop-ups to print.");
  printWindow.document.write(`
    <!doctype html>
    <html>
      <head>
        <title>${escapeHTML(title)}</title>
        <style>
          body { width: 280px; margin: 0 auto; font: 12px monospace; color: #000; line-height: 1.35; }
          h1, h2, p { margin: 4px 0; text-align: center; }
          h1 { font-size: 18px; }
          h2 { font-size: 14px; }
          table { width: 100%; border-collapse: collapse; }
          td { padding: 4px 0; vertical-align: top; }
          td:last-child { text-align: right; white-space: nowrap; }
          .meta { border-top: 1px dashed #000; border-bottom: 1px dashed #000; margin: 8px 0; padding: 6px 0; }
          .line { display: flex; justify-content: space-between; gap: 12px; text-align: left; }
          .total { border-top: 1px dashed #000; margin-top: 8px; padding-top: 8px; font-size: 14px; }
          .items { border-bottom: 1px dashed #000; margin: 8px 0; }
          @media print { @page { margin: 4mm; } }
        </style>
      </head>
      <body>${body}</body>
    </html>
  `);
  printWindow.document.close();
  printWindow.focus();
  setTimeout(() => printWindow.print(), 250);
};

// ---------- REQUEST SUCCESS POPUP ----------

// ---------- REQUEST SUCCESS POPUP ----------
function showRequestSuccess(container, user) {
  const successModal = openModal({
    title: "Request Submitted",
    content: `
        <div
          class="transaction-request-success"
          role="status"
          style="
            text-align: center;
            padding: 8px 12px 12px;
          "
        >
          <div
            class="transaction-request-success-icon"
            style="
              font-size: 38px;
              color: #16a34a;
              margin-bottom: 8px;
            "
          >
            <i class="bi bi-check-circle-fill" aria-hidden="true"></i>
          </div>

          <h3 style="
            font-size: 17px;
            margin: 0 0 6px;
          ">
            Request Submitted Successfully!
          </h3>

          <p style="
            font-size: 13px;
            line-height: 1.5;
            margin: 0 0 16px;
            color: #667085;
          ">
            Your Void / Refund request is waiting for
            Admin approval.
          </p>

          <button
            type="button"
            class="transaction-request-submit"
            id="transaction-request-success-ok"
            style="
              min-width: 90px;
              padding: 8px 20px;
            "
          >
            OK
          </button>
        </div>
      `,
    size: "small",
  });

  successModal?.element
    ?.querySelector("#transaction-request-success-ok")
    ?.addEventListener("click", async () => {
      successModal.close();
      await renderTransactions(container, user);
    });
}

// ---------- TRANSACTION DETAILS ----------
async function showTransactionDetails(transaction, user, container) {
  if (!Array.isArray(transaction.items)) {
    try {
      transaction = await api.getTransactionDetails(
        transaction.transactionId,
        user,
      );
    } catch (error) {
      showAlertPopup(error.message || "Could not load transaction details.");
      return;
    }
  }

  const items = Array.isArray(transaction.items) ? transaction.items : [];

  const status = String(transaction.status || "Completed").toLowerCase();

  const reversed = ["voided", "refunded"].includes(status);
  const refunded = status === "refunded";
  const effectiveNetTotal = refunded
    ? 0
    : Number(transaction.netTotal ?? transaction.total ?? 0);
  const refundedAmount = refunded
    ? Math.max(0, Number(transaction.total || 0) - Number(transaction.voidedAmount || 0))
    : 0;
  const hasVoidAdjustment = Number(transaction.voidedAmount || 0) > 0;
  const partialVoid =
    status === "completed" && hasVoidAdjustment;

  const requestStatus = String(transaction.requestStatus || "").toLowerCase();

  const reason =
    transaction.voidRefundReason || transaction.requestReason || "";

  const itemsHTML = items.length
    ? items
        .map(
          (item) => `
              <tr>
                <td>
                  ${escapeHTML(item.name || "Unnamed item")}
                  <small>${escapeHTML(item.sku || "")}</small>
                  ${Number(item.voidedQty || 0) > 0
                    ? `<small class="status-chip status-muted">Voided ${escapeHTML(item.voidedQty)} of ${escapeHTML(item.qty)}; ${escapeHTML(item.remainingQty)} remaining</small>`
                    : ""}
                  ${(transaction.voidRecords || [])
                    .filter((record) => Number(record.lineNo) === Number(item.lineNo))
                    .map((record) => `<small>Void: ${escapeHTML(record.voidedQuantity ?? record.requestedQuantity ?? "—")} unit(s), ${formatCurrency(record.approvedAmount)}${record.reason ? `; ${escapeHTML(record.reason)}` : ""}</small>`)
                    .join("")}
                  ${item.lineStatus === "Voided" && !(transaction.voidRecords || []).some((record) => Number(record.lineNo) === Number(item.lineNo))
                    ? `<small class="status-chip status-muted">Voided${item.voidReason ? `: ${escapeHTML(item.voidReason)}` : ""}</small>`
                    : ""}
                </td>

                <td>${escapeHTML(item.qty ?? 0)}</td>

                <td>${formatCurrency(getItemPrice(item))}</td>

                <td>
                  ${formatCurrency(getNetItemTotal(item))}
                  ${Number(item.voidedAmount || 0) > 0
                    ? `<small>Original: ${formatCurrency(getItemTotal(item))}</small><small>Voided: ${formatCurrency(item.voidedAmount)}</small>`
                    : ""}
                </td>
              </tr>
            `,
        )
        .join("")
    : `
          <tr>
            <td colspan="4">No item details available.</td>
          </tr>
        `;

  const statusLabel = partialVoid
    ? "Partially Voided Order"
    : reversed
    ? status === "voided"
      ? "Voided"
      : "Refunded"
    : "Completed Order";

  const requestContent = reversed
    ? `
          <section class="transaction-request-record">
            <h3>Reversal Record</h3>

            <p>
              <strong>Request Type:</strong>
              ${escapeHTML(
                transaction.requestType ||
                  (status === "voided" ? "Void" : "Refund"),
              )}
            </p>

            <p><strong>Recorded Reason:</strong></p>

            <div class="transaction-reason-display">
              ${escapeHTML(reason || "No reason recorded.")}
            </div>

            <p class="muted">
              This transaction is read-only.
            </p>
          </section>
        `
    : requestStatus === "pending"
      ? `
            <section class="transaction-request-record">
              <h3>Void / Refund Request</h3>

              <p>
                <strong>Request Type:</strong>
                ${escapeHTML(transaction.requestType || "—")}
              </p>

              <p><strong>Reason:</strong></p>

              <div class="transaction-reason-display">
                ${escapeHTML(transaction.requestReason || "—")}
              </div>

              <p class="transaction-pending-message">
                Request Pending Approval
              </p>
            </section>
          `
      : `
            <form
              id="void-refund-form"
              class="transaction-request-form"
            >
              <h3>Request Void / Refund</h3>

              <p class="muted">
                Select a request type and explain why this
                transaction needs to be reversed.
              </p>

              <div class="form-group">
                <label for="transaction-request-type">
                  Request Type *
                </label>

                <select
                  id="transaction-request-type"
                  name="requestType"
                  required
                >
                  <option value="">Select request type</option>
                  <option value="Void">Void</option>
                  <option value="Refund">Refund</option>
                </select>
              </div>

              <div class="form-group" id="transaction-void-scope-group" hidden>
                 <label for="transaction-void-scope">Void Scope *</label>
                 <select id="transaction-void-scope" name="voidScope">
                   <option value="order">Whole Order</option>
                   <option value="item">Individual Item</option>
                 </select>
              </div>


              <div class="form-group" id="transaction-void-item-group" hidden>
                 <label for="transaction-void-item">Item to Void *</label>
                 <select id="transaction-void-item" name="lineNo">
                   ${items
                     .filter((item) => Number(item.remainingQty ?? item.qty) > 0)
                     .map((item) =>
                       `<option value="${escapeHTML(item.lineNo)}">
                         ${escapeHTML(item.name || "Unnamed item")} - ${escapeHTML(item.remainingQty ?? item.qty)} available of ${escapeHTML(item.qty ?? 0)}
                       </option>`,
                     )
                     .join("")}
                 </select>
              </div>

              <div class="form-group" id="transaction-void-quantity-group" hidden>
                <label for="transaction-void-quantity">Quantity to Void *</label>
                <input
                  type="number"
                  id="transaction-void-quantity"
                  name="requestedQuantity"
                  min="0.01"
                  step="0.01"
                  required
                >
              </div>

              <div class="form-group">
                <label for="transaction-request-reason">
                  Reason *
                </label>

                <textarea
                  id="transaction-request-reason"
                  name="reason"
                  rows="3"
                  maxlength="500"
                  placeholder="Explain the reason for this request..."
                  required
                ></textarea>
              </div>

              <p
                id="transaction-request-error"
                class="transaction-request-error"
                role="alert"
                hidden
              ></p>

              <button
                type="submit"
                class="transaction-request-submit"
              >
                Request Void / Refund
              </button>
            </form>
          `;

  const customerName = String(transaction.customerName || "").trim();

  const customerContact = String(transaction.customerContact || "").trim();

  const discountAmount = getDiscountAmount(transaction);

  const adminActionsHTML = `
        <div class="approval-actions">
          <button
            type="button"
            class="btn btn--primary"
            id="admin-void-btn"
          >
            Void / Refund
          </button>
        </div>

        <form
          id="admin-void-form"
          class="transaction-request-form"
          hidden
        >
          <h3>Void / Refund</h3>

          <div class="form-group">
            <label for="admin-void-type">Request Type *</label>

            <select
              id="admin-void-type"
              name="requestType"
              required
            >
              <option value="">Select request type</option>
              <option value="Void">Void</option>
              <option value="Refund">Refund</option>
            </select>
          </div>

          <div class="form-group">
            <label for="admin-void-reason">Reason *</label>

            <textarea
              id="admin-void-reason"
              name="reason"
              rows="3"
              maxlength="255"
              placeholder="Explain the reason..."
              required
            ></textarea>
          </div>

          <p
            id="admin-void-error"
            class="transaction-request-error"
            role="alert"
            hidden
          ></p>

          <div class="approval-actions">
            <button
              type="button"
              class="btn btn--soft"
              id="admin-void-cancel"
            >
              Cancel
            </button>

            <button
              type="submit"
              class="btn btn--primary"
              id="admin-void-submit"
            >
              Apply
            </button>
          </div>
        </form>
`;

  const content = `
      <div class="transaction-status-section transaction-status-top">
        <span class="${
          reversed
            ? "transaction-status-reversed"
            : "transaction-status-completed"
        }">
          ${escapeHTML(statusLabel)}
        </span>
      </div>

      <div class="transaction-receipt">
        <div class="transaction-receipt-header">
          <h2>Lechon De Jay</h2>
          <p>Transaction Receipt</p>
        </div>

        <div class="transaction-receipt-info">
          <div>
            <strong>Order No.</strong>
            <span>${escapeHTML(transaction.orderNumber ?? "—")}</span>
          </div>

          <div>
            <strong>Transaction No.</strong>
            <span>${escapeHTML(transaction.transactionId ?? "—")}</span>
          </div>

          <div>
            <strong>Order Type</strong>
            <span>${escapeHTML(transaction.orderType || "—")}</span>
          </div>

          <div>
            <strong>Staff</strong>
            <span>${escapeHTML(transaction.staff || "—")}</span>
          </div>

          <div>
            <strong>Customer Name</strong>
            <span>${escapeHTML(customerName || "—")}</span>
          </div>

          <div>
            <strong>Customer Contact</strong>
            <span>${escapeHTML(customerContact || "—")}</span>
          </div>

          <div>
            <strong>Date & Time</strong>
            <span>${escapeHTML(formatDate(transaction.dateTime))}</span>
          </div>

          <div>
            <strong>Payment Method</strong>
            <span>${escapeHTML(getPayment(transaction))}</span>
          </div>
        </div>

        <h3 class="transaction-items-heading">
          Order Items
        </h3>

        <div class="table-responsive">
          <table class="data-table transaction-items-table">
            <thead>
              <tr>
                <th scope="col">Product</th>
                <th scope="col">Qty</th>
                <th scope="col">Price</th>
                <th scope="col">Amount</th>
              </tr>
            </thead>

            <tbody>${itemsHTML}</tbody>
          </table>
        </div>

        <div class="transaction-receipt-totals">
          <div>
            <span>Subtotal</span>
            <strong>${formatCurrency(transaction.subtotal)}</strong>
          </div>

          <div>
            <span>${escapeHTML(getDiscountLabel(transaction))}</span>
            <strong>${formatCurrency(discountAmount)}</strong>
          </div>

          <div>
            <span>Original Total</span>
            <strong>${formatCurrency(transaction.total)}</strong>
          </div>

          ${hasVoidAdjustment
            ? `<div>
                <span>Voided Amount</span>
                <strong>${formatCurrency(transaction.voidedAmount)}</strong>
              </div>
              ${refunded
                ? `<div><span>Refunded Amount</span><strong>${formatCurrency(refundedAmount)}</strong></div>`
                : ""}
              <div class="transaction-total-due">
                <span>${refunded ? "Effective Net Amount (Refunded)" : "Adjusted Net Total"}</span>
                <strong>${formatCurrency(effectiveNetTotal)}</strong>
              </div>`
            : refunded
              ? `<div>
                  <span>Refunded Amount</span>
                  <strong>${formatCurrency(refundedAmount)}</strong>
                </div>
                <div class="transaction-total-due">
                  <span>Effective Net Amount (Refunded)</span>
                  <strong>${formatCurrency(effectiveNetTotal)}</strong>
                </div>`
              : `<div class="transaction-total-due">
                  <span>Total Due</span>
                  <strong>${formatCurrency(transaction.total)}</strong>
                </div>`}

          <div>
            <span>Original Amount Received</span>
            <strong>${formatCurrency(getReceived(transaction))}</strong>
          </div>

          <div>
            <span>Original Change</span>
            <strong>${formatCurrency(getChange(transaction))}</strong>
          </div>
        </div>

        <div class="transaction-print-actions">
          <button type="button" class="btn btn--soft" id="print-kitchen-ticket">Print Kitchen Ticket</button>
          <button type="button" class="btn btn--soft" id="print-transaction-receipt">Print Receipt</button>
        </div>

                    ${user.role === "Admin" && !reversed && requestStatus !== "pending" ? adminActionsHTML : requestContent}
      </div>
    `;

  const requestDraftKey = `void-refund:${transaction.transactionId}`;
  let requestDraft = null;
  let adminVoidDraft = null;
  const modal = openModal({
    title: "Transaction Details",
    content,
    size: "large",
    onClose: () => {
      requestDraft?.clear();
      requestDraft?.dispose();
      adminVoidDraft?.clear();
      adminVoidDraft?.dispose();
    },
  });
  const requestForm = modal.element.querySelector("#void-refund-form");
  requestDraft = requestForm
    ? registerDraftForm(requestForm, user.id, requestDraftKey)
    : null;
  const adminVoidForm = modal.element.querySelector("#admin-void-form");
  adminVoidDraft = adminVoidForm
    ? registerDraftForm(adminVoidForm, user.id, requestDraftKey)
    : null;

  const kitchenButton = modal?.element?.querySelector("#print-kitchen-ticket");
  const receiptButton = modal?.element?.querySelector("#print-transaction-receipt");

  kitchenButton?.addEventListener("click", async () => {
    kitchenButton.disabled = true;
    try {
      const ticket = await api.getKitchenTicket(transaction.transactionId);
      const items = (ticket.items || [])
        .map(
          (item) =>
            `<tr><td>${escapeHTML(item.product_name)} x${escapeHTML(item.quantity)}</td></tr>`,
        )
        .join("");
      printHtml("Kitchen Ticket", `
        <h1>LECHON DE JAY</h1>
        <h2>KITCHEN TICKET</h2>
        <div class="meta">
          <p>Order# ${escapeHTML(ticket.order_number)}</p>
          <p>${escapeHTML(ticket.order_type)}</p>
        </div>
        <table class="items">${items}</table>
      `);
    } catch (error) {
      showAlertPopup(error.message || "Could not print the kitchen ticket.");
    } finally {
      kitchenButton.disabled = false;
    }
  });

  receiptButton?.addEventListener("click", async () => {
    receiptButton.disabled = true;
    try {
      const receipt = await api.getTransactionReceipt(transaction.transactionId);
      const voidRecords = Array.isArray(receipt.void_records)
        ? receipt.void_records
        : [];
      const items = (receipt.items || [])
        .map(
          (item) => {
            const lineVoids = voidRecords.filter(
              (record) => Number(record.line_no) === Number(item.line_no),
            );
            const voidDetails = lineVoids.map((record) =>
              `<small>Voided ${escapeHTML(record.requested_quantity ?? "—")} unit(s) · ${formatCurrency(record.approved_amount)}${record.reason ? ` · ${escapeHTML(record.reason)}` : ""}</small>`,
            ).join("");
            return `
            <tr>
              <td>
                ${escapeHTML(item.product_name)}
                <small>Original quantity: ${escapeHTML(item.quantity)} · Voided: ${escapeHTML(item.voided_quantity || 0)} · Remaining: ${escapeHTML(Number(item.quantity || 0) - Number(item.voided_quantity || 0))}</small>
                ${voidDetails}
                ${Number(item.voided_quantity || 0) > 0
                  ? `<small>Cumulative voided amount: ${formatCurrency(item.voided_amount)}</small>`
                  : ""}
              </td>
              <td>${formatCurrency(Math.max(0, Number(item.line_total || 0) - Number(item.voided_amount || 0)))}</td>
            </tr>`;
          },
        )
        .join("");
      const voidedAmount = Number(receipt.voided_total || 0);
      const netTotal = Math.max(
        0,
        Number(receipt.total_due || 0) - voidedAmount,
      );
      const refunded = receipt.status === "Refunded";
      const effectiveNet = refunded ? 0 : netTotal;
      const refundedAmount = refunded ? netTotal : 0;
      printHtml("Transaction Receipt", `
        <h1>LECHON DE JAY</h1>
        <h2>${refunded ? "Refunded Transaction Receipt" : "Transaction Receipt"}</h2>
        <div class="meta">
          <p>Order# ${escapeHTML(receipt.order_number)}</p>
          <p>Transaction# ${escapeHTML(receipt.transaction_id)}</p>
          <p>Status: ${escapeHTML(receipt.status || "Completed")}</p>
          <p>Date &amp; Time: ${escapeHTML(formatDate(receipt.date_time))}</p>
          <p>Order Type: ${escapeHTML(receipt.order_type || "—")}</p>
        </div>
        <table class="items">${items}</table>
        <p class="line">Subtotal <strong>${formatCurrency(receipt.subtotal)}</strong></p>
        <p class="line">Discount <strong>${formatCurrency(receipt.discount_amount)}</strong></p>
        <p class="line"><strong>Original Total</strong><strong>${formatCurrency(receipt.total_due)}</strong></p>
        ${voidedAmount > 0
          ? `<p class="line">Cumulative Voided Amount <strong>${formatCurrency(voidedAmount)}</strong></p>`
          : ""}
        ${refunded
          ? `<p class="line">Refunded Amount <strong>${formatCurrency(refundedAmount)}</strong></p>
             <p class="line total"><strong>Effective Net Amount (Refunded)</strong><strong>${formatCurrency(effectiveNet)}</strong></p>`
          : voidedAmount > 0
            ? `<p class="line total"><strong>Adjusted Net Total</strong><strong>${formatCurrency(effectiveNet)}</strong></p>`
            : `<p class="line total"><strong>Total</strong><strong>${formatCurrency(receipt.total_due)}</strong></p>`}
        <p class="line">Original Amount Tendered <strong>${formatCurrency(receipt.amount)}</strong></p>
        <p class="line">Original Change <strong>${formatCurrency(Number(receipt.amount || 0) - Number(receipt.total_due || 0))}</strong></p>
      `);
    } catch (error) {
      showAlertPopup(error.message || "Could not print the receipt.");
    } finally {
      receiptButton.disabled = false;
    }
  });

  if (reversed || requestStatus === "pending") return;

if (user.role === "Admin") {
  const voidForm = modal?.element?.querySelector("#admin-void-form");
  const voidBtn = modal?.element?.querySelector("#admin-void-btn");

  const errorEl = modal?.element?.querySelector("#admin-void-error");
  const submitBtn = modal?.element?.querySelector("#admin-void-submit");
  const cancelBtn = modal?.element?.querySelector("#admin-void-cancel");

  voidBtn?.addEventListener("click", () => {
    if (!voidForm) return;

    voidForm.hidden = false;
    voidBtn.disabled = true;

    voidForm.scrollIntoView({
      behavior: "smooth",
      block: "nearest",
    });
  });

  cancelBtn?.addEventListener("click", () => {
    if (!voidForm) return;

    adminVoidDraft?.clear();
    voidForm.reset();
    voidForm.hidden = true;
    voidBtn.disabled = false;

    if (errorEl) {
      errorEl.hidden = true;
      errorEl.textContent = "";
    }
  });

  voidForm?.addEventListener("submit", async (event) => {
    event.preventDefault();

    const type = voidForm.elements.requestType.value;

    const reasonText = voidForm.elements.reason.value.trim();

    errorEl.hidden = true;

    if (!type || !reasonText) {
      errorEl.textContent =
        "Choose Void or Refund and enter the reason.";

      errorEl.hidden = false;
      return;
    }

    submitBtn.disabled = true;
    submitBtn.textContent = "Applying...";

    try {
      await api.directVoidRefund(
        transaction.transactionId,
        type,
        reasonText
      );

      adminVoidDraft?.clear();
      modal?.close?.();

      await renderTransactions(container, user);
    } catch (error) {
      errorEl.textContent =
        error.message || "Unable to apply the change.";

      errorEl.hidden = false;

      submitBtn.disabled = false;
      submitBtn.textContent = "Apply";
    }
  });

  return;
}

  const form = requestForm;

  if (!form) return;

  const requestTypeInput = form.elements.requestType;
  const voidScopeGroup = form.querySelector("#transaction-void-scope-group");
  const voidScopeInput = form.elements.voidScope;
  const voidItemGroup = form.querySelector("#transaction-void-item-group");
  const voidQuantityGroup = form.querySelector(
    "#transaction-void-quantity-group",
  );
  const lineInput = form.elements.lineNo;
  const quantityInput = form.elements.requestedQuantity;

  const updateSelectedItem = () => {
    const selectedItem = items.find(
      (item) => Number(item.lineNo) === Number(lineInput.value),
    );
    const available = Number(
      selectedItem?.remainingQty ?? selectedItem?.qty ?? 0,
    );
    quantityInput.max = String(available);
    quantityInput.value = available > 0 ? String(available) : "";
  };

  const updateVoidScope = () => {
    const isVoid = requestTypeInput.value === "Void";
    const itemScope = isVoid && voidScopeInput.value === "item";
    voidScopeGroup.hidden = !isVoid;
    voidItemGroup.hidden = !itemScope;
    voidQuantityGroup.hidden = !itemScope;
    quantityInput.required = itemScope;
    if (itemScope) updateSelectedItem();
  };

  requestTypeInput.addEventListener("change", updateVoidScope);
  voidScopeInput.addEventListener("change", updateVoidScope);
  lineInput.addEventListener("change", updateSelectedItem);
  updateVoidScope();

  form.addEventListener("submit", async (event) => {
    event.preventDefault();

    const requestType = form.elements.requestType.value;
    const reasonText = form.elements.reason.value.trim();
    const voidScope = form.elements.voidScope.value;
    const lineNo = Number(form.elements.lineNo.value);
    const requestedQuantity = Number(quantityInput.value);
    const selectedItem = items.find(
      (item) => Number(item.lineNo) === lineNo,
    );
    const availableQuantity = Number(
      selectedItem?.remainingQty ?? selectedItem?.qty ?? 0,
    );

    const errorElement = form.querySelector("#transaction-request-error");

    const submitButton = form.querySelector(".transaction-request-submit");

    errorElement.hidden = true;

    if (!requestType || !reasonText) {
      errorElement.textContent =
        "Please select a request type and provide a reason.";

      errorElement.hidden = false;
      return;
    }

    if (
      requestType === "Void" &&
      voidScope === "item" &&
      (!Number.isInteger(lineNo) || lineNo < 1)
    ) {
      errorElement.textContent = "Please select an active item to void.";
      errorElement.hidden = false;
      return;
    }

    if (
      requestType === "Void" &&
      voidScope === "item" &&
      (!Number.isFinite(requestedQuantity) ||
        requestedQuantity <= 0 ||
        requestedQuantity > availableQuantity)
    ) {
      errorElement.textContent =
        "Enter a quantity greater than zero and no more than the item's remaining quantity.";
      errorElement.hidden = false;
      return;
    }

    submitButton.disabled = true;
    submitButton.textContent = "Submitting...";

    try {
      await api.requestTransactionAction({
        transactionId: transaction.transactionId,
        requestType,
        reason: reasonText,
        staff: user.name,
        lineNo:
          requestType === "Void" && voidScope === "item"
            ? lineNo
            : null,
        requestedQuantity:
          requestType === "Void" && voidScope === "item"
            ? requestedQuantity
            : null,
      });

      requestDraft?.clear();
      modal.close();
      showRequestSuccess(container, user);
    } catch (error) {
      errorElement.textContent =
        error.message || "Unable to submit the request.";

      errorElement.hidden = false;

      submitButton.disabled = false;
      submitButton.textContent = "Request Void / Refund";
    }
  });
}

// ---------- RENDER TRANSACTIONS ----------
export async function renderTransactions(container, user) {
  container.innerHTML = `
      <h1 class="page-title">Transactions</h1>
      <p class="muted">Loading transaction records...</p>
    `;

  try {
    const transactions = await api.getTransactions(user);

    container.innerHTML = `
        <div class="page-header">
          <div>
            <h1 class="page-title">
              ${
                user.role === "Admin"
                  ? "Transactions & Approvals"
                  : "Transactions"
              }
            </h1>

            <p class="muted">
              View receipts and review saved sales transactions.
            </p>
          </div>
        </div>

        <div id="transactions-table"></div>
      `;

    const tableContainer = container.querySelector("#transactions-table");

    renderTable(tableContainer, {
      columns: [
        {
          key: "transactionId",
          label: "Transaction #",
        },
        {
          key: "orderNumber",
          label: "Order #",
        },
        {
          key: "dateTime",
          label: "Date & Time",
          render: (t) => escapeHTML(formatDate(t.dateTime)),
        },
        {
          key: "staff",
          label: "Cashier",
          render: (t) => escapeHTML(t.staff || "—"),
        },
        {
          key: "itemName",
          label: "Items",
          render: (t) =>
            escapeHTML(
              t.itemName || t.items?.map((item) => item.name).join(", ") || "—",
            ),
        },
        {
          key: "paymentMethod",
          label: "Payment",
          render: (t) => escapeHTML(getPayment(t)),
        },
        {
          key: "total",
          label: "Total",
          render: (t) => {
            const refunded = getStatus(t) === "Refunded";
            const adjusted = refunded || Number(t.voidedAmount || 0) > 0;
            if (!adjusted) return formatCurrency(t.total);
            const effectiveNet = refunded ? 0 : Number(t.netTotal ?? t.total);
            return `<div>${refunded ? "Effective net" : "Adjusted net"}: ${formatCurrency(effectiveNet)}</div><div>Original: ${formatCurrency(t.total)}</div>${refunded ? `<div>Refunded: ${formatCurrency(Math.max(0, Number(t.total) - Number(t.voidedAmount || 0)))}</div>` : ""}`;
          },
        },
        {
          key: "status",
          label: "Status",
          render: (t) =>
            Number(t.voidedAmount || 0) > 0 && getStatus(t) === "Completed"
              ? `<span class="status-chip status-warning">Partially Voided</span>`
              : statusChip(getStatus(t)),
        },
      ],

      data: transactions,

      searchKeys: [
        "transactionId",
        "orderNumber",
        "staff",
        "itemName",
        "customerName",
        "customerContact",
      ],

      filters: [
        {
          label: "Completed",
          value: "completed",
          predicate: (t) => getStatus(t).toLowerCase() === "completed",
        },
        {
          label: "Voided",
          value: "voided",
          predicate: (t) => getStatus(t).toLowerCase() === "voided",
        },
        {
          label: "Refunded",
          value: "refunded",
          predicate: (t) => getStatus(t).toLowerCase() === "refunded",
        },
      ],

      pageSize: 8,

      emptyMessage: "No transactions have been recorded yet.",

      onRowClick: (transaction) => {
        showTransactionDetails(transaction, user, container);
      },
    });

    if (user.role === "Admin") {
      container.insertAdjacentHTML(
        "beforeend",
        `
            <h2 class="page-title" style="margin-top:2rem">
              Approval Requests
            </h2>

            <div id="approvals-table"></div>
          `,
      );

      await renderApprovals(
        container.querySelector("#approvals-table"),
        user,
        () => renderTransactions(container, user),
      );
    }
  } catch (error) {
    console.error("Transactions loading error:", error);

    container.innerHTML = `
        <h1 class="page-title">Transactions</h1>

        <p class="muted">
          Unable to load transactions. Please try again.
        </p>
      `;
  }
}
