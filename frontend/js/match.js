// Match a missed item to the transaction that paid it, on any account.
// Remembering the match lets transactions like it count from then on.
import * as api from "./api.js";
import { escapeHtml, notifyChange } from "./state.js";
import { openModal, closeModal } from "./modal.js";
import { money, shortDate, todayIso } from "./format.js";

const WINDOW_DAYS = 21;
const TOLERANCE = 0.15;

const shift = (iso, days) => {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
};
const dayGap = (a, b) => Math.abs((new Date(`${a}T00:00:00Z`) - new Date(`${b}T00:00:00Z`)) / 86400000);

function label(a) {
  return a.name.toLowerCase().startsWith(a.owner.toLowerCase()) ? a.name : `${a.owner} ${a.name}`;
}

export function openMatchModal(item, accounts) {
  const usable = accounts.filter((a) => !a.private);
  const state = { account: item.account_id ?? (usable[0] && usable[0].id), q: "", anyAmount: false };
  const today = todayIso();
  const from = shift(item.date, -WINDOW_DAYS);
  const to = shift(item.date, WINDOW_DAYS) < today ? shift(item.date, WINDOW_DAYS) : today;

  openModal(
    `
    <h3>Match ${escapeHtml(item.name)} ${money(Math.abs(item.amount))}, due ${shortDate(item.date)}</h3>
    <p class="section-note">Pick the transaction that ${item.amount < 0 ? "paid" : "brought in"} it. Switch account if it went through somewhere else.</p>
    <form class="filters" id="m-filters">
      <label class="field">Account<select id="m-account">${usable
        .map((a) => `<option value="${a.id}" ${a.id === state.account ? "selected" : ""}>${escapeHtml(label(a))}${a.id === item.account_id ? " (planned)" : ""}</option>`)
        .join("")}</select></label>
      <label class="field grow">Search<input id="m-q" placeholder="Words in the description"></label>
      <label class="check"><input type="checkbox" id="m-any"> Any amount</label>
    </form>
    <label class="check" style="margin:12px 0"><input type="checkbox" id="m-remember" checked> Remember: transactions like this on this account count for ${escapeHtml(item.name)} from now on</label>
    <div id="m-results"><p class="section-note">Loading…</p></div>
    <div id="ed-feedback"></div>`,
    (body) => {
      const results = body.querySelector("#m-results");
      const load = async () => {
        const data = await api.searchTransactions({
          from, to, accounts: state.account, q: state.q, dir: item.amount < 0 ? "out" : "in", hide_moves: "",
        });
        let rows = data.months.flatMap((m) => m.transactions);
        const close = (t) => Math.abs(t.amount - item.amount) <= Math.max(0.01, TOLERANCE * Math.abs(item.amount));
        if (!state.anyAmount && !state.q) rows = rows.filter(close);
        rows.sort((a, b) => Math.abs(a.amount - item.amount) - Math.abs(b.amount - item.amount) || dayGap(a.date, item.date) - dayGap(b.date, item.date));
        if (!rows.length) {
          results.innerHTML = `<div class="empty">Nothing ${state.anyAmount || state.q ? "" : "near this amount "}on this account between ${shortDate(from)} and ${shortDate(to)}. Try another account${state.anyAmount ? "" : ", tick Any amount"} or search.</div>`;
          return;
        }
        results.innerHTML = `
          <div class="scroll-x"><table class="lt">
            <thead><tr><th>Date</th><th>Description</th><th class="num">Amount £</th><th></th></tr></thead>
            <tbody>${rows
              .map(
                (t) => `<tr>
                <td class="mono">${shortDate(t.date)}</td>
                <td>${escapeHtml(t.description)}${t.internal ? ' <span class="pill">moved</span>' : ""}${close(t) ? "" : ' <span class="pill warn">different amount</span>'}</td>
                <td class="num ${t.amount > 0 ? "blue" : ""}">${money(t.amount, { sign: true })}</td>
                <td><button type="button" class="btn btn-small btn-primary" data-pick="${t.id}">Match</button></td></tr>`
              )
              .join("")}</tbody>
          </table></div>`;
        results.querySelectorAll("[data-pick]").forEach((b) =>
          b.addEventListener("click", async () => {
            try {
              await api.matchTransaction(item.key, [parseInt(b.dataset.pick, 10)], body.querySelector("#m-remember").checked);
              closeModal();
              notifyChange();
            } catch (err) {
              body.querySelector("#ed-feedback").innerHTML = `<div class="notice red">${escapeHtml(err.message)}</div>`;
            }
          })
        );
      };
      const run = () => load().catch((err) => (results.innerHTML = `<div class="notice red">${escapeHtml(err.message)}</div>`));
      let timer = null;
      const form = body.querySelector("#m-filters");
      const changed = () => {
        state.account = parseInt(body.querySelector("#m-account").value, 10);
        state.q = body.querySelector("#m-q").value.trim();
        state.anyAmount = body.querySelector("#m-any").checked;
        clearTimeout(timer);
        timer = setTimeout(run, 200);
      };
      form.addEventListener("change", changed);
      form.querySelector("#m-q").addEventListener("input", changed);
      form.addEventListener("submit", (e) => e.preventDefault());
      run();
    },
    { wide: true }
  );
}
