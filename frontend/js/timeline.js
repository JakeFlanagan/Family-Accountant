import { escapeHtml } from "./state.js";
import { money, dayLabel, isWeekend, isMonthStart, shortDate } from "./format.js";

// Lanes: one row per account, one column per day, each scheduled item a
// clickable chip showing the amount and the account's balance afterwards.
// A transfer shows twice: leaving one account's lane and arriving in the other's.
export function renderTimeline(container, overview, { onEventClick, showBalance = true } = {}) {
  const { days, people, events, today } = overview;

  // Accounts in people order (each person's accounts as the Accounts page lists them).
  const lanes = [];
  const seen = new Set();
  for (const p of people) {
    for (const a of p.accounts) {
      if (seen.has(a.id)) continue;
      seen.add(a.id);
      lanes.push({ key: String(a.id), id: a.id, name: a.name, owner: p.name, private: a.private });
    }
  }

  const byCell = new Map();
  const used = new Set();
  events.forEach((e, i) => {
    const lane = e.account_id != null && seen.has(e.account_id) ? String(e.account_id) : "none";
    used.add(lane);
    const key = `${lane}|${e.date}`;
    if (!byCell.has(key)) byCell.set(key, []);
    byCell.get(key).push(i);
  });
  // Only accounts with something on them in the window, plus a lane for
  // anything that has no account set.
  const shown = lanes.filter((l) => used.has(l.key));
  if (used.has("none")) shown.push({ key: "none", name: "No account set", owner: "" });

  const holidays = overview.holidays || {};
  const dayClass = (d) =>
    [d === today ? "today" : "", isWeekend(d) ? "weekend" : "", holidays[d] ? "holiday" : "", isMonthStart(d) && d !== days[0] ? "month-start" : ""]
      .filter(Boolean)
      .join(" ");

  const head = `
    <div class="lane head" role="row">
      <div class="lane-name">Account</div>
      ${days
        .map((d) => {
          const label = isMonthStart(d) ? shortDate(d) : dayLabel(d);
          const hol = holidays[d];
          return `<div class="${dayClass(d)}" title="${escapeHtml(hol ? `${shortDate(d)}: ${hol}. Banks are shut: standing orders and direct debits go the next working day, pay and benefits the one before.` : shortDate(d))}">${label}${hol ? '<span class="ribbon">Bank hol</span>' : ""}</div>`;
        })
        .join("")}
    </div>`;

  const ownerOf = (l) => (l.owner && !l.name.toLowerCase().startsWith(l.owner.toLowerCase()) ? l.owner : "");

  const rows = shown
    .map((l) => {
      const cells = days
        .map((d) => {
          const idx = byCell.get(`${l.key}|${d}`) || [];
          const chips = idx
            .map((i) => {
              const e = events[i];
              const cls = ["ev", e.kind, e.below_zero ? "bad" : "", e.account_id == null ? "noacc" : "", e.done ? "done" : "", e.done_by === "hand" ? "hand" : ""].join(" ");
              const after = showBalance && e.balance_after != null ? `<div class="after">→ ${money(e.balance_after)}</div>` : "";
              const who = e.person ? ` · ${e.person}` : "";
              const moved = e.due_date ? `due ${dayLabel(e.due_date)}${isMonthStart(e.due_date) || e.due_date.slice(5, 7) !== e.date.slice(5, 7) ? ` ${shortDate(e.due_date).split(" ")[1]}` : ""}` : "";
              const why = e.moved_why === "weekend" ? "a weekend" : e.moved_why;
              const title = `${e.name}: ${money(e.amount, { sign: true })}${e.account_name ? ` · ${e.account_name}` : " · no account"}${who}${e.done_by === "hand" ? " · marked as gone through" : e.done ? " · seen in the bank" : ""}${moved ? ` · ${moved}, which is ${why}, so it moves to the ${e.kind === "income" ? "working day before" : "next working day"}` : ""}`;
              const note = moved ? `<div class="moved">↷ ${escapeHtml(moved)}</div>` : "";
              return `<button type="button" class="${cls}" data-ev="${i}" title="${escapeHtml(title)}"><div>${escapeHtml(e.name)}</div><div class="amt">${money(e.amount, { sign: true })}</div>${note}${after}</button>`;
            })
            .join("");
          return `<div class="${[d === today ? "today" : "", holidays[d] ? "holiday" : "", isMonthStart(d) && d !== days[0] ? "month-start" : ""].filter(Boolean).join(" ")}">${chips}</div>`;
        })
        .join("");
      const owner = ownerOf(l);
      const name = `${escapeHtml(l.name)}${owner ? `<span class="lane-owner">${escapeHtml(owner)}</span>` : ""}`;
      return `<div class="lane"><div class="lane-name">${name}</div>${cells}</div>`;
    })
    .join("");

  container.innerHTML = `
    <div class="scroll-x">
      <div class="lanes" style="--days:${days.length}; min-width:${110 + days.length * 76}px">${head}${rows || ""}</div>
    </div>
    ${shown.length ? "" : '<div class="empty">Nothing due in or out of any account in this window.</div>'}
    <div class="legend">
      <span><i style="background:var(--ink)"></i>Bill</span>
      <span><i style="background:var(--grey)"></i>Spending</span>
      <span><i style="background:#f4f4f1;border-left:4px double var(--grey)"></i>Transfer (shows in both accounts)</span>
      <span><i style="background:var(--blue)"></i>Income</span>
      <span><i style="background:var(--red)"></i>Takes the account below zero</span>
      <span><i style="background:none;border:1px dashed var(--ink)"></i>No account set</span>
      ${showBalance ? "<span>→ that account's balance after</span>" : ""}
    </div>`;

  if (onEventClick) {
    container.querySelectorAll("[data-ev]").forEach((btn) => {
      btn.addEventListener("click", () => onEventClick(events[parseInt(btn.dataset.ev, 10)]));
    });
  }
}
