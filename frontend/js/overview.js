import * as api from "./api.js";
import { escapeHtml, notifyChange } from "./state.js";
import { money, shortDate, sectionHead } from "./format.js";
import { renderTimeline } from "./timeline.js";
import { openBalanceModal, openAccountModal, openTransferModal, openPaymentModal } from "./editors.js";
import { openMatchModal } from "./match.js";

const LEVEL = { action: "red", check: "amber", info: "muted" };

export function flattenAccounts(overview) {
  return overview.people.flatMap((p) => p.accounts);
}

export async function renderOverview(container) {
  const st = await api.householdState(14, 12);
  const ov = st.overview;
  const profiles = ov.people.map(({ id, name, kind }) => ({ id, name, kind }));
  const accounts = flattenAccounts(ov);

  container.innerHTML = `
    <section class="cards" id="ov-cards"></section>
    <section class="section">${sectionHead(1, "Needs attention")}<div id="ov-exceptions"></div></section>
    <section class="section">${sectionHead(2, "Next 14 days, by account", '<a href="#schedule">Open full schedule</a>')}
      <p class="section-note">Click a payment to mark it as already gone through when the bank is behind, or to edit it.</p>
      <div id="ov-timeline" class="section"></div></section>
    <section class="section">${sectionHead(3, "Accounts", '<a href="#accounts">Manage accounts</a>')}<div id="ov-balances"></div></section>`;

  renderNowCards(container.querySelector("#ov-cards"), st, accounts);
  renderExceptions(container.querySelector("#ov-exceptions"), ov, profiles, accounts);
  renderTimeline(container.querySelector("#ov-timeline"), ov, {
    onEventClick: (e) => openPaymentModal(e, profiles, accounts),
  });
  renderBalances(container.querySelector("#ov-balances"), ov, profiles, st);
  return ov;
}

function asOfText(iso) {
  if (!iso) return "";
  // last_sync is stored in UTC as "YYYY-MM-DD HH:MM:SS".
  const d = new Date(`${iso.replace(" ", "T")}Z`);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString("en-GB", { weekday: "short", hour: "2-digit", minute: "2-digit" });
}

function renderNowCards(el, st, accounts) {
  const now = st.now;
  const hh = st.household;
  const cards = [];
  if (now.hub) {
    const h = now.hub;
    const typed = h.balance_source === "override";
    cards.push(`
      <div class="card clickable" data-hub="${h.id}" title="Type the balance your banking app shows">
        <div class="card-top"><span>${escapeHtml(h.name)}</span><span class="${typed ? "amber" : "muted"}">${typed ? "your figure" : "from the bank"}</span></div>
        <div class="card-figure">£${money(h.balance)}</div>
        <div class="card-note">${typed ? `Bank still says £${money(h.bank_balance)}. ` : ""}Bank checked ${escapeHtml(asOfText(now.as_of)) || "never"}. Click to correct it.</div>
      </div>`);
  }
  if (now.before_payday && now.payday) {
    const b = now.before_payday;
    cards.push(`
      <div class="card ${b.lowest < 0 ? "status-action" : "status-ok"}">
        <div class="card-top"><span>Left before ${shortDate(now.payday)}</span><span class="muted">payday</span></div>
        <div class="card-figure ${b.balance < 0 ? "red" : ""}">£${money(b.balance)}</div>
        <div class="card-note">£${money(now.hub.balance)} now, less £${money(b.out)} still to go out${b.in ? `, plus £${money(b.in)} still to come in` : ""}. Lowest £${money(b.lowest)} on ${shortDate(b.lowest_date)}.${b.early.map((e) => ` Next month's ${escapeHtml(e.name)} (£${money(e.amount)}) arrives early on ${shortDate(e.date)} and isn't counted.`).join("")}</div>
      </div>`);
  }
  if (now.cards.length) {
    cards.push(`
      <div class="card">
        <div class="card-top"><span>Onto cards, next 7 days</span><span class="muted">top-ups</span></div>
        ${now.cards
          .map((c) => `<div class="split-label"><span>${escapeHtml(c.name)} <span class="muted tiny">${shortDate(c.date)}</span></span><span class="mono">£${money(c.amount)}</span></div>`)
          .join("")}
      </div>`);
  }
  if (hh && hh.enabled) {
    const people = hh.people.filter((p) => p.wants_share);
    cards.push(`
      <div class="card">
        <div class="card-top"><span>Shares this month</span><a href="#budget" class="muted">budget</a></div>
        ${hh.shared_wants ? `<div class="split-label"><span>Shared wants, off the top</span><span class="mono">£${money(hh.shared_wants)}</span></div>` : ""}
        ${people
          .map((p) => `<div class="split-label"><span>${escapeHtml(p.name)}'s card</span><span class="mono ${p.over ? "red" : ""}">${p.over ? `over £${money(p.over)}` : `£${money(p.card)}`}</span></div>`)
          .join("")}
      </div>`);
  }
  el.innerHTML = cards.join("");
  const hub = el.querySelector("[data-hub]");
  if (hub) {
    const acc = accounts.find((a) => a.id === parseInt(hub.dataset.hub, 10));
    hub.addEventListener("click", () => acc && openBalanceModal(acc));
  }
}

function renderExceptions(el, ov, profiles, accounts) {
  if (!ov.exceptions.length) {
    el.innerHTML = '<div class="empty">No exceptions. Every account covers what is due from it in the next 14 days.</div>';
    return;
  }
  el.innerHTML = `
    <div class="scroll-x">
      <table class="lt">
        <thead><tr><th style="width:40px" class="num">#</th><th style="width:130px">Type</th><th style="width:110px">Person</th><th>Detail</th><th>Suggested action</th><th class="num" style="width:110px">Figure £</th></tr></thead>
        <tbody>
          ${ov.exceptions
            .map(
              (x, i) => `
            <tr>
              <td class="num">${i + 1}</td>
              <td class="type ${LEVEL[x.level]}">${escapeHtml(x.type)}</td>
              <td>${escapeHtml(x.person)}</td>
              <td>${escapeHtml(x.detail)}</td>
              <td class="muted">${escapeHtml(x.action)}${x.suggestion ? ` <button type="button" class="btn btn-small" data-plan="${i}">Plan it</button>` : ""}${
                x.match ? ` <button type="button" class="btn btn-small" data-match="${i}">Match</button>` : ""
              }${
                x.dismiss_key ? ` <button type="button" class="btn btn-small" data-dismiss="${i}">Dismiss</button>` : ""
              }</td>
              <td class="num ${LEVEL[x.level]}">${x.figure != null ? money(x.figure) : escapeHtml(x.figure_text || "")}</td>
            </tr>`
            )
            .join("")}
        </tbody>
      </table>
    </div>`;
  el.querySelectorAll("[data-dismiss]").forEach((b) =>
    b.addEventListener("click", async () => {
      await api.dismiss(ov.exceptions[parseInt(b.dataset.dismiss, 10)].dismiss_key);
      notifyChange();
    })
  );
  el.querySelectorAll("[data-match]").forEach((b) =>
    b.addEventListener("click", () => openMatchModal(ov.exceptions[parseInt(b.dataset.match, 10)].match, accounts))
  );
  el.querySelectorAll("[data-plan]").forEach((b) =>
    b.addEventListener("click", () =>
      openTransferModal({ profiles, accounts, prefill: ov.exceptions[parseInt(b.dataset.plan, 10)].suggestion })
    )
  );
}

function nextText(a) {
  if (a.shortfall) return `<span class="red strong">Short ${money(-a.shortfall.balance)} by ${shortDate(a.shortfall.date)}</span>`;
  if (a.next) return `${shortDate(a.next.date)}, ${escapeHtml(a.next.name)} ${money(a.next.amount, { sign: true })}`;
  return "None in next 14 days";
}

const GROUPS = [
  { key: "hub", title: "Where everything runs through" },
  { key: "cards", title: "Cards fed from it" },
  { key: "savings", title: "Savings" },
  { key: "other", title: "Other accounts" },
];

function groupOf(a, hubId) {
  if (a.id === hubId) return "hub";
  if (a.role === "spending" || a.role === "bills") return "cards";
  if (a.role === "savings") return "savings";
  return "other";
}

function renderBalances(el, ov, profiles, st) {
  const accounts = flattenAccounts(ov);
  if (!accounts.length) {
    el.innerHTML = '<div class="empty">No accounts yet. <button type="button" class="btn btn-small" id="ov-add-account">Add the first account</button></div>';
    el.querySelector("#ov-add-account").addEventListener("click", () =>
      openAccountModal({ profiles, profileId: profiles[0] && profiles[0].id })
    );
    return;
  }
  const owner = new Map(ov.people.flatMap((p) => p.accounts.map((a) => [a.id, p.name])));
  const hubId = st.now.hub ? st.now.hub.id : null;
  const label = (a) => {
    const o = owner.get(a.id) || "";
    return a.name.toLowerCase().startsWith(o.toLowerCase()) ? a.name : `${o} ${a.name}`;
  };
  el.innerHTML = `
    <div class="scroll-x">
      <table class="bk">
        <thead><tr><th>Account</th><th>Bank</th><th class="num">Balance £</th><th class="num" title="The lowest the balance gets in the next 14 days">Lowest ahead £</th><th class="next">Next movement</th><th></th></tr></thead>
        <tbody>
          ${GROUPS.map((g) => {
            const rows = accounts.filter((a) => groupOf(a, hubId) === g.key);
            if (!rows.length) return "";
            return `<tr class="grp"><td colspan="6">${g.title}</td></tr>
            ${rows
              .map(
                (a) => `
              <tr class="clickable" data-acc="${a.id}" title="Update balance">
                <td class="indent">${escapeHtml(label(a))}</td>
                <td>${escapeHtml(a.bank)}</td>
                <td class="num ${a.shortfall ? "red strong" : ""}">${a.private ? '<span class="muted">private</span>' : money(a.balance)}${a.balance_source === "override" ? ' <span class="pill warn" title="Typed in: the bank feed is behind">typed</span>' : ""}</td>
                <td class="num ${a.lowest && a.lowest.balance < 0 ? "red" : ""}" title="${a.lowest ? `${escapeHtml(a.lowest.name)} on ${a.lowest.date}` : ""}">${a.lowest && !a.private ? money(a.lowest.balance) : ""}</td>
                <td class="next">${a.private ? '<span class="muted">not tracked</span>' : nextText(a)}</td>
                <td>${a.private ? "" : `<a href="#transactions?account=${a.id}" data-stop>Transactions</a>`}</td>
              </tr>`
              )
              .join("")}`;
          }).join("")}
          <tr class="tot"><td colspan="2">All accounts</td><td class="num">${money(ov.totals.balance)}</td><td colspan="3"></td></tr>
        </tbody>
      </table>
    </div>`;
  const byId = new Map(accounts.map((a) => [a.id, a]));
  el.querySelectorAll("[data-stop]").forEach((a) => a.addEventListener("click", (e) => e.stopPropagation()));
  el.querySelectorAll("[data-acc]").forEach((row) =>
    row.addEventListener("click", () => {
      const a = byId.get(parseInt(row.dataset.acc, 10));
      if (!a.private) openBalanceModal(a);
    })
  );
}
