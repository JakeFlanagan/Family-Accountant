// Edit dialogs shared by every page: income, bills/spending/savings items,
// accounts, pots and balances.
import * as api from "./api.js";
import { escapeHtml, notifyChange } from "./state.js";
import { openModal, closeModal } from "./modal.js";
import { renderScheduleFields, readScheduleFields } from "./schedule.js";
import { ROLE_LABELS, money, accountLabel } from "./format.js";

const DEFAULT_ROLE = { income: "income", needs: "bills", wants: "spending", savings: "savings" };

function personSelect(profiles, selectedId, label = "Person") {
  return `
    <label class="field">${label}
      <select id="ed-person">
        ${profiles.map((p) => `<option value="${p.id}" ${p.id === selectedId ? "selected" : ""}>${escapeHtml(p.name)}</option>`).join("")}
      </select>
    </label>`;
}

function accountOptions(accounts, profiles, selectedId) {
  const groups = profiles
    .map((p) => {
      const own = accounts.filter((a) => a.profile_id === p.id);
      if (!own.length) return "";
      return `<optgroup label="${escapeHtml(p.name)}">${own
        .map((a) => {
          const name = a.name.toLowerCase().startsWith(p.name.toLowerCase()) ? a.name : `${p.name} ${a.name}`;
          return `<option value="${a.id}" ${a.id === selectedId ? "selected" : ""}>${escapeHtml(name)}${a.bank ? ` (${escapeHtml(a.bank)})` : ""}</option>`;
        })
        .join("")}</optgroup>`;
    })
    .join("");
  return `<option value="">No account</option>${groups}`;
}

function guessAccount(accounts, profileId, kind) {
  const role = DEFAULT_ROLE[kind];
  const match = accounts.find((a) => a.profile_id === profileId && a.role === role);
  if (match) return match.id;
  // Everything runs through the household's bills account unless said otherwise.
  const hub = accounts.find((a) => a.role === "bills" && a.owner === "Household");
  return hub ? hub.id : null;
}

function readNumber(body, selector) {
  const raw = body.querySelector(selector).value.trim();
  if (raw === "") return NaN;
  return parseFloat(raw.replace(/[£,\s]/g, ""));
}

function showError(body, message) {
  body.querySelector("#ed-feedback").innerHTML = `<div class="notice red">${escapeHtml(message)}</div>`;
}

async function guarded(body, fn) {
  try {
    await fn();
    closeModal();
    notifyChange();
  } catch (err) {
    showError(body, err.message);
  }
}

function actions(existing, deleteLabel = "Delete") {
  return `
    <div id="ed-feedback"></div>
    <div class="form-actions">
      ${existing ? `<button type="button" class="btn btn-danger" id="ed-delete">${deleteLabel}</button><span class="spacer"></span>` : ""}
      <button type="button" class="btn" id="ed-cancel">Cancel</button>
      <button type="submit" class="btn btn-primary" id="ed-save">Save</button>
    </div>`;
}

function wire(body, { onSave, onDelete }) {
  body.querySelector("#ed-cancel").addEventListener("click", closeModal);
  const del = body.querySelector("#ed-delete");
  if (del && onDelete) {
    del.addEventListener("click", () => {
      if (del.dataset.armed) {
        guarded(body, onDelete);
      } else {
        del.dataset.armed = "1";
        del.textContent = "Click again to delete";
      }
    });
  }
  body.querySelector("form").addEventListener("submit", (e) => {
    e.preventDefault();
    guarded(body, onSave);
  });
}

export function openIncomeModal({ profiles, accounts, profileId, existing = null, choosePerson = false }) {
  const accountId = existing ? existing.account_id : guessAccount(accounts, profileId, "income");
  openModal(
    `
    <h3>${existing ? "Edit" : "Add"} income</h3>
    <form class="form" novalidate>
      ${choosePerson || existing ? personSelect(profiles, profileId, "Whose income") : ""}
      <label class="field">Name<input id="ed-name" value="${existing ? escapeHtml(existing.name) : ""}" required></label>
      <div class="form-row">
        <label class="field">Amount £<input id="ed-amount" class="num-input" inputmode="decimal" value="${existing ? existing.amount.toFixed(2) : ""}"></label>
        <label class="field">Lands in<select id="ed-account">${accountOptions(accounts, profiles, accountId)}</select></label>
      </div>
      <div id="ed-schedule" class="form"></div>
      ${actions(existing)}
    </form>`,
    (body) => {
      renderScheduleFields(body.querySelector("#ed-schedule"), existing ? existing.schedule : null);
      const pidOf = () => (body.querySelector("#ed-person") ? parseInt(body.querySelector("#ed-person").value, 10) : profileId);
      wire(body, {
        onSave: async () => {
          const data = {
            name: body.querySelector("#ed-name").value.trim(),
            amount: readNumber(body, "#ed-amount"),
            schedule: readScheduleFields(body.querySelector("#ed-schedule")),
            account_id: body.querySelector("#ed-account").value ? parseInt(body.querySelector("#ed-account").value, 10) : null,
            profile_id: pidOf(),
          };
          if (!data.name) throw new Error("Give it a name.");
          if (Number.isNaN(data.amount)) throw new Error("Enter an amount.");
          if (existing) await api.updateIncome(profileId, existing.id, data);
          else await api.createIncome(pidOf(), data);
        },
        onDelete: existing ? () => api.deleteIncome(profileId, existing.id) : null,
      });
    }
  );
}

export function openLineItemModal({ profiles, accounts, profileId, bucket, labels, existing = null, choosePerson = false }) {
  if (existing && existing.planned_buy) {
    import("./wants.js").then((m) => m.openBuyById(existing.id));
    return;
  }
  const isSavings = bucket === "savings";
  const accountId = existing ? existing.account_id : guessAccount(accounts, profileId, bucket);
  const status = existing ? existing.status : "normal";
  const label = (labels && labels[bucket]) || { needs: "Bill", wants: "Spending item", savings: "Savings item" }[bucket];
  // Set by the standing order(s) that pay it: one number, typed in the order.
  const fromTransfer = !!(existing && existing.from_transfer);
  const payers = existing && existing.paid_by && existing.paid_by.length ? existing.paid_by.map((t) => escapeHtml(t.name)).join(" and ") : "";
  openModal(
    `
    <h3>${existing ? "Edit" : "Add"} item <span class="muted">· ${escapeHtml(label)}</span></h3>
    <form class="form" novalidate>
      <div class="form-row">
        ${choosePerson || existing ? personSelect(profiles, profileId, "Whose money (Household = shared)") : ""}
        ${isSavings ? "" : `<label class="field">Counts as
          <select id="ed-bucket">
            <option value="needs" ${bucket === "needs" ? "selected" : ""}>${escapeHtml((labels && labels.needs) || "Needs")}</option>
            <option value="wants" ${bucket === "wants" ? "selected" : ""}>${escapeHtml((labels && labels.wants) || "Wants")}</option>
          </select></label>`}
      </div>
      <label class="field">Name<input id="ed-name" value="${existing ? escapeHtml(existing.name) : ""}"></label>
      <div class="form-row">
        <label class="field">${fromTransfer ? "A month £" : "Amount £"}<input id="ed-amount" class="num-input" inputmode="decimal" value="${existing ? existing.amount.toFixed(2) : ""}" ${fromTransfer ? "readonly" : ""}></label>
        <label class="field">${isSavings ? "Goes to" : "Paid from"}<select id="ed-account">${accountOptions(accounts, profiles, accountId)}</select></label>
      </div>
      ${fromTransfer ? `<p class="section-note">This figure comes from ${payers}. Change the transfer and this line, the budget and the forecast all follow.</p>` : payers ? `<p class="section-note">${payers} works its size out from this line, so it pays for it on the timeline.</p>` : ""}
      ${isSavings ? "" : `<label class="check"><input type="checkbox" id="ed-essential" ${existing && existing.essential ? "checked" : ""}> Essential: must be paid whatever happens</label>`}
      <label class="field">Flag
        <select id="ed-status">
          <option value="normal" ${status === "normal" ? "selected" : ""}>Normal</option>
          <option value="warning" ${status === "warning" ? "selected" : ""}>Warning</option>
          <option value="urgent" ${status === "urgent" ? "selected" : ""}>Urgent</option>
        </select>
      </label>
      ${isSavings ? '<p class="section-note">Savings are allocations, so they carry no date and stay off the timeline.</p>' : fromTransfer ? "" : '<div id="ed-schedule" class="form"></div>'}
      ${actions(existing)}
    </form>`,
    (body) => {
      if (!isSavings && !fromTransfer) {
        renderScheduleFields(body.querySelector("#ed-schedule"), existing ? existing.schedule : null, { allowNone: true });
      }
      const pidOf = () => (body.querySelector("#ed-person") ? parseInt(body.querySelector("#ed-person").value, 10) : profileId);
      wire(body, {
        onSave: async () => {
          const data = {
            bucket: body.querySelector("#ed-bucket") ? body.querySelector("#ed-bucket").value : bucket,
            essential: !!(body.querySelector("#ed-essential") && body.querySelector("#ed-essential").checked),
            profile_id: pidOf(),
            name: body.querySelector("#ed-name").value.trim(),
            amount: readNumber(body, "#ed-amount"),
            status: body.querySelector("#ed-status").value,
            schedule: isSavings || fromTransfer ? { type: "none" } : readScheduleFields(body.querySelector("#ed-schedule")),
            show_on_board: false,
            account_id: body.querySelector("#ed-account").value ? parseInt(body.querySelector("#ed-account").value, 10) : null,
          };
          if (!data.name) throw new Error("Give it a name.");
          if (Number.isNaN(data.amount)) throw new Error("Enter an amount.");
          if (existing) await api.updateLineItem(profileId, existing.id, data);
          else await api.createLineItem(pidOf(), data);
        },
        onDelete: existing ? () => api.deleteLineItem(profileId, existing.id) : null,
      });
    }
  );
}

export function openAccountModal({ profiles, profileId, existing = null }) {
  const role = existing ? existing.role : "bills";
  openModal(
    `
    <h3>${existing ? "Edit" : "Add"} account</h3>
    <form class="form" novalidate>
      ${personSelect(profiles, existing ? existing.profile_id : profileId)}
      <div class="form-row">
        <label class="field">Name<input id="ed-name" value="${existing ? escapeHtml(existing.name) : ""}" placeholder="Bills"></label>
        <label class="field">Bank<input id="ed-bank" value="${existing ? escapeHtml(existing.bank) : ""}" placeholder="Starling"></label>
      </div>
      <div class="form-row">
        <label class="field">Role
          <select id="ed-role">
            ${Object.entries(ROLE_LABELS).map(([k, v]) => `<option value="${k}" ${k === role ? "selected" : ""}>${v}</option>`).join("")}
          </select>
        </label>
        <label class="field">Balance £<input id="ed-balance" class="num-input" inputmode="decimal" value="${existing ? existing.balance.toFixed(2) : "0.00"}"></label>
      </div>
      <label class="check"><input type="checkbox" id="ed-private" ${existing && existing.private ? "checked" : ""}> Private: don't track this account's balance or spending</label>
      <p class="section-note">For someone's own spending card. Money sent to it counts as spent, and the app never asks for its balance.</p>
      <h4 class="form-sub">Details</h4>
      <p class="section-note">For paying in and telling people where to pay. Only a card's last 4 digits are kept: the full number and CVV belong in Proton Pass.</p>
      <label class="field">Name on account<input id="ed-holder" value="${existing ? escapeHtml(existing.holder || "") : ""}" autocomplete="off"></label>
      <div class="form-row">
        <label class="field">Sort code<input id="ed-sort" value="${existing ? escapeHtml(existing.sort_code || "") : ""}" inputmode="numeric" placeholder="12-34-56" autocomplete="off"></label>
        <label class="field">Account number<input id="ed-accno" value="${existing ? escapeHtml(existing.account_number || "") : ""}" inputmode="numeric" placeholder="12345678" autocomplete="off"></label>
      </div>
      <div class="form-row">
        <label class="field">Card, last 4 digits<input id="ed-last4" value="${existing ? escapeHtml(existing.card_last4 || "") : ""}" inputmode="numeric" maxlength="4" placeholder="1234" autocomplete="off"></label>
        <label class="field">Card expiry<input id="ed-expiry" value="${existing && existing.card_expiry ? `${existing.card_expiry.slice(5, 7)}/${existing.card_expiry.slice(2, 4)}` : ""}" inputmode="numeric" placeholder="MM/YY" autocomplete="off"></label>
      </div>
      ${actions(existing, "Delete account")}
    </form>`,
    (body) => {
      wire(body, {
        onSave: async () => {
          const data = {
            name: body.querySelector("#ed-name").value.trim(),
            bank: body.querySelector("#ed-bank").value.trim(),
            role: body.querySelector("#ed-role").value,
            balance: readNumber(body, "#ed-balance"),
            profile_id: parseInt(body.querySelector("#ed-person").value, 10),
            private: body.querySelector("#ed-private").checked,
            holder: body.querySelector("#ed-holder").value.trim(),
            sort_code: body.querySelector("#ed-sort").value.trim(),
            account_number: body.querySelector("#ed-accno").value.trim(),
            card_last4: body.querySelector("#ed-last4").value.trim(),
            card_expiry: body.querySelector("#ed-expiry").value.trim(),
          };
          if (!data.name) throw new Error("Give the account a name.");
          if (data.private && Number.isNaN(data.balance)) data.balance = 0;
          if (Number.isNaN(data.balance)) throw new Error("Enter a balance.");
          if (existing) await api.updateAccount(existing.id, data);
          else await api.createAccount(data.profile_id, data);
        },
        onDelete: existing ? () => api.deleteAccount(existing.id) : null,
      });
    }
  );
}

export function openDetailsModal(account, profiles) {
  const expiry = account.card_expiry ? `${account.card_expiry.slice(5, 7)}/${account.card_expiry.slice(2, 4)}` : "";
  const rows = [
    ["Name on account", account.holder],
    ["Sort code", account.sort_code],
    ["Account number", account.account_number],
    ["Card", account.card_last4 ? `ending ${account.card_last4}` : ""],
    ["Card expiry", expiry],
  ];
  const copyable = new Set(["Name on account", "Sort code", "Account number"]);
  const both = account.sort_code && account.account_number ? `${account.sort_code} ${account.account_number}` : "";
  openModal(
    `
    <h3>Details: ${escapeHtml(accountLabel(account.owner, account.name))}</h3>
    ${account.bank ? `<p class="section-note">${escapeHtml(account.bank)}</p>` : ""}
    <table class="lt">
      <tbody>${rows
        .map(
          ([k, v]) => `<tr><th style="width:40%">${k}</th><td class="mono">${v ? escapeHtml(v) : '<span class="muted">not set</span>'}${
            v && copyable.has(k) ? ` <button type="button" class="btn btn-small" data-copy="${escapeHtml(k === "Sort code" ? v.replace(/-/g, "") : v)}">Copy</button>` : ""
          }</td></tr>`
        )
        .join("")}</tbody>
    </table>
    <div id="ed-feedback"></div>
    <div class="form-actions">
      ${both ? `<button type="button" class="btn" data-copy="${escapeHtml(both)}">Copy sort code and number</button><span class="spacer"></span>` : ""}
      <button type="button" class="btn" id="dt-edit">Edit</button>
      <button type="button" class="btn btn-primary" id="dt-close">Close</button>
    </div>`,
    (body) => {
      body.querySelector("#dt-close").addEventListener("click", closeModal);
      body.querySelector("#dt-edit").addEventListener("click", () => openAccountModal({ profiles, existing: account }));
      body.querySelectorAll("[data-copy]").forEach((b) =>
        b.addEventListener("click", async () => {
          try {
            await navigator.clipboard.writeText(b.dataset.copy);
            const was = b.textContent;
            b.textContent = "Copied";
            setTimeout(() => (b.textContent = was), 1200);
          } catch {
            showError(body, "Couldn't copy: the browser blocked the clipboard.");
          }
        })
      );
    }
  );
}

export function openBalanceModal(account) {
  const linked = !!account.connection_id;
  const override = account.balance_source === "override";
  const bankNote = linked
    ? `<p class="section-note">The bank last reported <b>£${money(override ? account.bank_balance : account.balance)}</b>. If your banking app shows something different because the bank feed is behind, type what it shows. Your figure is used until the bank reports a new balance${override && account.override_at ? `. You typed this at ${escapeHtml(account.override_at.replace("T", " "))}` : ""}.</p>`
    : `<p class="section-note">Currently ${money(account.balance)}, last confirmed ${account.balance_updated ? escapeHtml(account.balance_updated) : "never"}. Saving marks it as checked today even if the figure hasn't changed.</p>`;
  openModal(
    `
    <h3>Balance: ${escapeHtml(accountLabel(account.owner, account.name))}</h3>
    <form class="form" novalidate>
      ${bankNote}
      <label class="field">Balance £<input id="ed-balance" class="num-input" inputmode="decimal" value="${account.balance.toFixed(2)}"></label>
      <div id="ed-today"></div>
      ${linked && override ? '<p><button type="button" class="btn btn-small" id="ed-use-bank">Use the bank\'s figure again</button></p>' : ""}
      ${actions(null)}
    </form>`,
    (body) => {
      const input = body.querySelector("#ed-balance");
      input.focus();
      input.select();
      // Today's planned payments on this account that the app hasn't seen yet:
      // tick the ones already in the figure being typed.
      let todays = [];
      api.getOverview(1).then((ov) => {
        todays = ov.events.filter((e) => e.account_id === account.id && e.date === ov.today && e.done_by !== "bank");
        if (!todays.length) return;
        body.querySelector("#ed-today").innerHTML = `
          <p class="section-note">Due today on this account. Tick the ones already in this balance so they aren't counted again:</p>
          ${todays
            .map(
              (e, i) => `<label class="check"><input type="checkbox" data-today="${i}" ${e.done ? "checked" : ""}> ${escapeHtml(e.name)} <span class="mono">${money(e.amount, { sign: true })}</span></label>`
            )
            .join("")}`;
      });
      const useBank = body.querySelector("#ed-use-bank");
      if (useBank) {
        useBank.addEventListener("click", () =>
          guarded(body, async () => {
            await api.clearBalanceOverride(account.id);
          })
        );
      }
      wire(body, {
        onSave: async () => {
          const balance = readNumber(body, "#ed-balance");
          if (Number.isNaN(balance)) throw new Error("Enter a balance.");
          await api.confirmBalance(account.id, balance);
          for (const box of body.querySelectorAll("[data-today]")) {
            const e = todays[parseInt(box.dataset.today, 10)];
            if (box.checked && !e.done) await api.markDone(e.key);
            if (!box.checked && e.done_by === "hand") await api.unmarkDone(e.key);
          }
        },
      });
    }
  );
}

// One planned payment on the timeline: say whether it has gone through, or
// edit the bill, income or transfer behind it.
export function openPaymentModal(event, profiles, accounts) {
  const what = event.kind === "income" ? "income" : event.kind === "transfer" ? "transfer" : "bill";
  const verb = event.amount > 0 ? "arrived" : "gone out";
  const state =
    event.done_by === "bank"
      ? `<p class="section-note">Matched to a transaction from the bank today.</p>`
      : event.done_by === "hand"
        ? `<p class="section-note">You marked this as already ${verb}, so it isn't counted again in the forecast.</p>`
        : `<p class="section-note">Not seen in the bank data yet, so the forecast still counts it. If it has already ${verb} and the balance shows it, mark it here.</p>`;
  openModal(
    `
    <h3>${escapeHtml(event.name)}</h3>
    <form class="form" novalidate>
      <p><span class="mono">${money(event.amount, { sign: true })}</span> · ${escapeHtml(event.date)} · ${escapeHtml(event.account_name || "no account")}${event.person ? ` · ${escapeHtml(event.person)}` : ""}</p>
      ${state}
      <div id="ed-feedback"></div>
      <div class="form-actions">
        <button type="button" class="btn" id="ed-edit">Edit this ${what}</button>
        <span class="spacer"></span>
        ${
          event.done_by === "hand"
            ? '<button type="button" class="btn" id="ed-undo">Not gone through yet</button>'
            : event.done_by === "bank"
              ? ""
              : `<button type="submit" class="btn btn-primary" id="ed-mark">Already ${verb}</button>`
        }
      </div>
    </form>`,
    (body) => {
      body.querySelector("#ed-edit").addEventListener("click", () => {
        closeModal();
        openEventEditor(event, profiles, accounts);
      });
      const undo = body.querySelector("#ed-undo");
      if (undo) undo.addEventListener("click", () => guarded(body, () => api.unmarkDone(event.key)));
      body.querySelector("form").addEventListener("submit", (e) => {
        e.preventDefault();
        if (body.querySelector("#ed-mark")) guarded(body, () => api.markDone(event.key));
      });
    }
  );
}

export function openPotModal({ profileId, existing = null }) {
  const canDelete = existing && !existing.is_general;
  openModal(
    `
    <h3>${existing ? "Edit" : "Add"} pot</h3>
    <form class="form" novalidate>
      <label class="field">Name<input id="ed-name" value="${existing ? escapeHtml(existing.name) : ""}"></label>
      <div class="form-row">
        <label class="field">Balance £<input id="ed-balance" class="num-input" inputmode="decimal" value="${existing ? existing.balance.toFixed(2) : "0.00"}"></label>
        <label class="field">Target £<input id="ed-target" class="num-input" inputmode="decimal" value="${existing && existing.target != null ? existing.target.toFixed(2) : ""}" placeholder="optional"></label>
      </div>
      ${actions(canDelete)}
    </form>`,
    (body) => {
      wire(body, {
        onSave: async () => {
          const target = readNumber(body, "#ed-target");
          const data = {
            name: body.querySelector("#ed-name").value.trim(),
            balance: readNumber(body, "#ed-balance"),
            target: Number.isNaN(target) ? null : target,
          };
          if (!data.name) throw new Error("Give the pot a name.");
          if (Number.isNaN(data.balance)) throw new Error("Enter a balance.");
          if (existing) await api.updatePot(profileId, existing.id, data);
          else await api.createPot(profileId, data);
        },
        onDelete: canDelete ? () => api.deletePot(profileId, existing.id) : null,
      });
    }
  );
}

// prefill: { from_account_id, to_account_id, amount, date } for a suggested one-off top-up.
export function openTransferModal({ profiles, accounts, existing = null, prefill = null }) {
  const from = existing ? existing.from_account_id : prefill ? prefill.from_account_id : null;
  const to = existing ? existing.to_account_id : prefill ? prefill.to_account_id : null;
  const amount = existing ? existing.amount : prefill ? prefill.amount : null;
  const mode = existing ? existing.amount_mode || "fixed" : "fixed";
  const schedule = existing ? existing.schedule : prefill ? { type: "once", anchor_date: prefill.date } : null;
  openModal(
    `
    <h3>${existing ? "Edit" : "Plan"} transfer</h3>
    <form class="form" novalidate>
      <div class="form-row">
        <label class="field">From<select id="ed-from">${accountOptions(accounts, profiles, from).replace('<option value="">No account</option>', '<option value="">Choose…</option>')}</select></label>
        <label class="field">To<select id="ed-to">${accountOptions(accounts, profiles, to).replace('<option value="">No account</option>', '<option value="">Choose…</option>')}</select></label>
      </div>
      <div class="choice">
        <label><input type="radio" name="ed-mode" value="fixed" ${mode === "fixed" ? "checked" : ""}> <span>Fixed amount</span></label>
        <label><input type="radio" name="ed-mode" value="wants_weekly" ${mode === "wants_weekly" ? "checked" : ""}> <span>Their share of Wants<br><span class="muted tiny">The receiver's share of the household Wants, less their own Wants items, spread over the days to the next reset. Recalculated each time; a week that runs past the reset takes those days from the next month.</span></span></label>
        <label><input type="radio" name="ed-mode" value="line_weekly" ${mode === "line_weekly" ? "checked" : ""}> <span>Pay for bill lines<br><span class="muted tiny">For a food or fuel card: the monthly total of the lines ticked below, spread the same way. Those lines then come off the timeline, since this top-up stands in for them.</span></span></label>
      </div>
      <div id="ed-lines" class="hidden"></div>
      <div class="form-row">
        <label class="field" id="ed-amount-field">Amount £<input id="ed-amount" class="num-input" inputmode="decimal" value="${amount ? amount.toFixed(2) : ""}"></label>
        <label class="field">Label<input id="ed-name" value="${existing ? escapeHtml(existing.custom_name || "") : ""}" placeholder="optional"></label>
      </div>
      <div id="ed-schedule" class="form"></div>
      <label class="check"><input type="checkbox" id="ed-by-hand" ${existing && existing.by_hand ? "checked" : ""}> I make this one myself <span class="muted tiny">it lands the day I do it, weekends and bank holidays included. Leave unticked for a standing order, which waits for the next working day.</span></label>
      <p class="section-note">Moves between two of one person's accounts don't change their budget. Regular moves to someone else's account count as money out for one and in for the other.</p>
      ${actions(existing)}
    </form>`,
    (body) => {
      renderScheduleFields(body.querySelector("#ed-schedule"), schedule, { allowOnce: true });
      const modeNow = () => body.querySelector('input[name="ed-mode"]:checked').value;
      const linesBox = body.querySelector("#ed-lines");
      const chosen = new Set(existing ? existing.line_item_ids || [] : []);
      let lines = null;
      const drawLines = () => {
        const mode = modeNow();
        if (mode === "wants_weekly" || !lines) return;
        const label = (l) => `${escapeHtml(l.person)}: ${escapeHtml(l.name)}`;
        if (mode === "fixed") {
          // Picked: the line takes its monthly figure from this order.
          const one = [...chosen][0];
          linesBox.innerHTML = `<label class="field">Counts in the budget as
            <select id="ed-line"><option value="">Nothing, just a move</option>${lines
              // Not a line a worked-out top-up already reads its size from.
              .filter((l) => !l.paid_by.some((t) => t.amount_mode === "line_weekly" && (!existing || t.id !== existing.id)))
              .map((l) => `<option value="${l.id}" ${l.id === one ? "selected" : ""}>${label(l)}</option>`).join("")}</select>
            <span class="muted tiny">Pick the budget line this standing order pays for. The line then shows this order's amount as a monthly figure, so the number is only typed here.</span></label>`;
        } else {
          linesBox.innerHTML = `<div class="field">Lines this top-up pays for<div class="checks">${lines
            .filter((l) => l.bucket !== "savings" && !l.from_transfer)
            .map((l) => `<label class="check"><input type="checkbox" data-line="${l.id}" ${chosen.has(l.id) ? "checked" : ""}> ${label(l)} <span class="muted mono">£${money(l.monthly)}/month</span></label>`)
            .join("")}</div></div>`;
        }
      };
      const loadLines = async () => {
        if (lines) return drawLines();
        linesBox.innerHTML = '<p class="section-note">Loading bill lines…</p>';
        try {
          const st = await api.householdState();
          lines = st.household.lines.slice().sort((a, b) => a.person.localeCompare(b.person) || a.name.localeCompare(b.name));
          drawLines();
        } catch (err) {
          linesBox.innerHTML = `<div class="notice red">${escapeHtml(err.message || err)}</div>`;
        }
      };
      const syncMode = () => {
        body.querySelector("#ed-amount-field").classList.toggle("hidden", modeNow() !== "fixed");
        linesBox.classList.toggle("hidden", modeNow() === "wants_weekly");
        if (modeNow() !== "wants_weekly") loadLines();
      };
      body.querySelectorAll('input[name="ed-mode"]').forEach((r) => r.addEventListener("change", syncMode));
      syncMode();
      wire(body, {
        onSave: async () => {
          const pick = (sel) => (body.querySelector(sel).value ? parseInt(body.querySelector(sel).value, 10) : null);
          const data = {
            name: body.querySelector("#ed-name").value.trim(),
            amount_mode: modeNow(),
            by_hand: body.querySelector("#ed-by-hand").checked,
            line_item_ids: body.querySelector("#ed-line")
              ? (body.querySelector("#ed-line").value ? [parseInt(body.querySelector("#ed-line").value, 10)] : [])
              : [...body.querySelectorAll("[data-line]:checked")].map((c) => parseInt(c.dataset.line, 10)),
            amount: modeNow() === "fixed" ? readNumber(body, "#ed-amount") : null,
            from_account_id: pick("#ed-from"),
            to_account_id: pick("#ed-to"),
            schedule: readScheduleFields(body.querySelector("#ed-schedule")),
          };
          if (!data.from_account_id || !data.to_account_id) throw new Error("Choose both accounts.");
          if (data.from_account_id === data.to_account_id) throw new Error("From and to must be different accounts.");
          if (data.amount_mode === "fixed" && (Number.isNaN(data.amount) || data.amount <= 0)) throw new Error("Enter an amount.");
          if (data.amount_mode === "line_weekly" && !data.line_item_ids.length) throw new Error("Tick the lines this top-up pays for.");
          if (data.amount_mode !== "fixed" && data.schedule.type === "once") throw new Error("A worked-out amount needs a repeating schedule, e.g. every 1 week.");
          if (data.schedule.type === "once") data.line_item_ids = [];
          if (existing) await api.updateTransfer(existing.id, data);
          else await api.createTransfer(data);
        },
        onDelete: existing ? () => api.deleteTransfer(existing.id) : null,
      });
    }
  );
}

// Open the right editor for a timeline event.
export async function openEventEditor(event, profiles, accounts) {
  const st = await api.householdState();
  const hb = st.household;
  const id = event.source.id;
  if (event.source.type === "transfer") {
    const existing = st.transfers.find((x) => x.id === id);
    if (existing) openTransferModal({ profiles, accounts, existing });
  } else if (event.source.type === "income") {
    const existing = hb.income_lines.find((x) => x.id === id);
    if (existing) openIncomeModal({ profiles, accounts, profileId: existing.profile_id, existing });
  } else {
    const existing = hb.lines.find((x) => x.id === id);
    if (existing) openLineItemModal({ profiles, accounts, profileId: existing.profile_id, bucket: existing.bucket, labels: hb.labels, existing });
  }
}
