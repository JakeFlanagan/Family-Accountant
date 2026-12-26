import * as api from "./api.js";
import { escapeHtml, notifyChange } from "./state.js";
import { money, sectionHead, shortDate, longDate, accountLabel } from "./format.js";
import { describeSchedule } from "./schedule.js";
import { renderTimeline } from "./timeline.js";
import { flattenAccounts } from "./overview.js";
import { openEventEditor, openIncomeModal, openLineItemModal, openTransferModal, openPaymentModal } from "./editors.js";

const RANGES = [14, 31, 62];
const STATE = {
  done: '<span class="pill ok">Done</span>',
  missed: '<span class="pill bad">Missed</span>',
  pending: '<span class="pill warn">Not yet</span>',
  dismissed: '<span class="pill">Dismissed</span>',
  marked: '<span class="pill ok">Marked done</span>',
  "no data": '<span class="pill">No data</span>',
};
let range = 31;

export async function renderSchedulePage(container) {
  const st = await api.householdState(range, 12);
  const ov = st.overview;
  const hb = st.household;
  const labels = hb.labels;
  const profiles = ov.people.map(({ id, name, kind }) => ({ id, name, kind }));
  const accounts = flattenAccounts(ov);
  const accName = new Map(accounts.map((a) => [a.id, accountLabel(a.owner, a.name)]));
  const transfers = st.transfers;
  const nameOf = new Map(profiles.map((p) => [p.id, p]));

  const transferAmount = (t) =>
    t.amount_mode !== "fixed"
      ? `<span class="muted tiny">${t.amount_mode === "wants_weekly" ? "from Wants" : "bill lines"}</span> ${t.next_amount != null ? money(t.next_amount) : "auto"}`
      : money(t.amount);
  const rows = [];
  // Finished one-offs are hidden, as on the Budget page.
  const live = (x) => x.next_date || x.schedule.type !== "once";
  transfers.filter(live).forEach((x) => rows.push({ profile: nameOf.get(x.from_profile_id), kind: "transfer", label: "Transfer", x }));
  hb.income_lines.filter(live).forEach((x) => rows.push({ profile: nameOf.get(x.profile_id), kind: "income", label: "Income", x }));
  // A line paid by a transfer shows once, as that transfer.
  hb.lines
    .filter((x) => x.bucket !== "savings" && !x.paid_by.length && live(x))
    .forEach((x) => rows.push({ profile: nameOf.get(x.profile_id), kind: x.bucket, label: labels[x.bucket], x }));
  rows.sort((a, b) => {
    const da = a.x.next_date || "9999";
    const db = b.x.next_date || "9999";
    return da === db ? a.x.name.localeCompare(b.x.name) : da < db ? -1 : 1;
  });

  const firstPerson = profiles[0] ? profiles[0].id : null;

  container.innerHTML = `
    <section class="section">
      ${sectionHead(
        1,
        "Timeline",
        `<div class="section-tools">
          <div class="person-tabs" role="group" aria-label="Range">
            ${RANGES.map((r) => `<button type="button" data-range="${r}" aria-pressed="${r === range}">${r} days</button>`).join("")}
          </div>
        </div>`
      )}
      <p class="section-note">${longDate(ov.start)} to ${longDate(ov.end)}. Click any item to change it; balances run forward from today's figures.</p>
      <div id="sp-timeline" class="section"></div>
    </section>
    <section class="section">
      ${sectionHead(2, "Last 10 days, planned against actual")}
      <p class="section-note">Checked against transactions from linked banks and imported statements. "No data" means the account has no transactions to check against.</p>
      ${
        ov.recent.length
          ? `<div class="scroll-x"><table class="lt">
        <thead><tr><th>Due</th><th>Person</th><th>Item</th><th class="num">Planned £</th><th>Actual</th><th>State</th></tr></thead>
        <tbody>${ov.recent
          .map(
            (r, i) => `<tr>
            <td class="mono">${shortDate(r.date)}</td><td>${escapeHtml(r.person)}</td><td>${escapeHtml(r.name)}</td>
            <td class="num">${money(r.amount, { sign: true })}</td>
            <td class="tiny">${r.actual ? `${shortDate(r.actual.date)} · ${money(r.actual.amount, { sign: true })} · ${escapeHtml(r.actual.description)}` : ""}</td>
            <td>${STATE[r.state]}${r.state === "missed" ? ` <button type="button" class="btn btn-small" data-dismiss="${i}">Dismiss</button>` : ""}${r.state === "pending" || r.state === "missed" || r.state === "no data" ? ` <button type="button" class="btn btn-small" data-markdone="${i}">Went through</button>` : ""}${r.state === "marked" ? ` <button type="button" class="btn btn-small" data-unmark="${i}">Undo</button>` : ""}</td>
          </tr>`
          )
          .join("")}</tbody></table></div>`
          : '<div class="empty">Nothing was due in the last 10 days.</div>'
      }
    </section>
    <section class="section">
      ${sectionHead(
        3,
        "Scheduled items",
        `<div class="section-tools">
          <button type="button" class="btn" id="sp-add-income">Add income</button>
          <button type="button" class="btn" id="sp-add-bill">Add bill</button>
          <button type="button" class="btn" id="sp-add-spend">Add spending item</button>
          <button type="button" class="btn" id="sp-add-transfer">Add transfer</button>
        </div>`
      )}
      ${
        rows.length
          ? `<div class="scroll-x"><table class="lt">
        <thead><tr><th>Next</th><th>Person</th><th>Item</th><th>Type</th><th>Repeats</th><th>Account</th><th class="num">Amount £</th></tr></thead>
        <tbody>
          ${rows
            .map(
              (r, i) => `
            <tr class="clickable" data-row="${i}">
              <td class="mono">${r.x.next_date ? shortDate(r.x.next_date) : "<span class='muted'>undated</span>"}</td>
              <td>${escapeHtml(r.profile.name)}</td>
              <td>${escapeHtml(r.x.name)}</td>
              <td>${escapeHtml(r.label)}</td>
              <td class="muted">${describeSchedule(r.x.schedule)}</td>
              <td>${
                r.kind === "transfer"
                  ? `${escapeHtml(r.x.from_name)} → ${escapeHtml(r.x.to_name)}`
                  : r.x.account_id ? escapeHtml(accName.get(r.x.account_id) || "") : '<span class="amber">none</span>'
              }</td>
              <td class="num ${r.kind === "income" ? "blue" : ""}">${r.kind === "transfer" ? transferAmount(r.x) : money(r.kind === "income" ? r.x.amount : -r.x.amount, { sign: true })}</td>
            </tr>`
            )
            .join("")}
        </tbody>
      </table></div>`
          : '<div class="empty">Nothing scheduled yet. Add income and bills with the buttons above.</div>'
      }
    </section>`;

  renderTimeline(container.querySelector("#sp-timeline"), ov, {
    onEventClick: (e) => openPaymentModal(e, profiles, accounts),
  });

  container.querySelectorAll("[data-dismiss]").forEach((b) =>
    b.addEventListener("click", async () => {
      await api.dismiss(ov.recent[parseInt(b.dataset.dismiss, 10)].key);
      notifyChange();
    })
  );
  container.querySelectorAll("[data-markdone]").forEach((b) =>
    b.addEventListener("click", async () => {
      await api.markDone(ov.recent[parseInt(b.dataset.markdone, 10)].key);
      notifyChange();
    })
  );
  container.querySelectorAll("[data-unmark]").forEach((b) =>
    b.addEventListener("click", async () => {
      await api.unmarkDone(ov.recent[parseInt(b.dataset.unmark, 10)].key);
      notifyChange();
    })
  );
  container.querySelectorAll("[data-range]").forEach((b) =>
    b.addEventListener("click", () => {
      range = parseInt(b.dataset.range, 10);
      renderSchedulePage(container);
    })
  );

  container.querySelectorAll("[data-row]").forEach((tr) =>
    tr.addEventListener("click", () => {
      const r = rows[parseInt(tr.dataset.row, 10)];
      if (r.kind === "transfer") {
        openTransferModal({ profiles, accounts, existing: r.x });
      } else if (r.kind === "income") {
        openIncomeModal({ profiles, accounts, profileId: r.profile.id, existing: r.x });
      } else {
        openLineItemModal({ profiles, accounts, profileId: r.profile.id, bucket: r.x.bucket, labels, existing: r.x });
      }
    })
  );

  container.querySelector("#sp-add-income").addEventListener("click", () =>
    openIncomeModal({ profiles, accounts, profileId: firstPerson, choosePerson: true })
  );
  container.querySelector("#sp-add-bill").addEventListener("click", () =>
    openLineItemModal({ profiles, accounts, profileId: firstPerson, bucket: "needs", labels, choosePerson: true })
  );
  container.querySelector("#sp-add-transfer").addEventListener("click", () => openTransferModal({ profiles, accounts }));
  container.querySelector("#sp-add-spend").addEventListener("click", () =>
    openLineItemModal({ profiles, accounts, profileId: firstPerson, bucket: "wants", labels, choosePerson: true })
  );
}
