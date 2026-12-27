// The Wants page: planned buys on a calendar, which month's Wants pay for
// them, and what's left to spend each week.
import * as api from "./api.js";
import { escapeHtml, notifyChange } from "./state.js";
import { openModal, closeModal } from "./modal.js";
import { money, sectionHead, shortDate, accountLabel, isWeekend } from "./format.js";

let shownMonth = null; // calendar month on screen, "2027-01"

const monthName = (key, year = false) =>
  new Date(`${key.slice(0, 7)}-01T00:00:00`).toLocaleDateString("en-GB", year ? { month: "long", year: "numeric" } : { month: "long" });
const monthLabel = (m) => `${monthName(m.key)} (${shortDate(m.start)} to ${shortDate(m.end)})`;
const pad = (n) => String(n).padStart(2, "0");
const round = (n) => Math.round(n * 100) / 100;
const sum = (rows, f) => round(rows.reduce((s, r) => s + f(r), 0));

function addMonths(ym, n) {
  const [y, m] = ym.split("-").map(Number);
  const d = new Date(y, m - 1 + n, 1);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}`;
}

function calendar(view, ym) {
  const [y, m] = ym.split("-").map(Number);
  const lead = (new Date(y, m - 1, 1).getDay() + 6) % 7;
  const days = new Date(y, m, 0).getDate();
  const names = new Map(view.people.map((p) => [p.id, p.name]));
  const cells = [];
  for (let i = 0; i < lead; i++) cells.push('<div class="cal-day out"></div>');
  for (let d = 1; d <= days; d++) {
    const iso = `${ym}-${pad(d)}`;
    const topups = view.topups.filter((t) => t.date === iso);
    const buys = view.buys.filter((b) => b.date === iso);
    const past = iso < view.today;
    cells.push(`<div class="cal-day ${iso === view.today ? "today" : ""} ${isWeekend(iso) ? "weekend" : ""} ${past ? "past" : ""}">
      ${past ? `<span class="cal-num">${d}</span>` : `<button type="button" class="cal-num" data-day="${iso}" aria-label="Plan a buy on ${shortDate(iso)}">${d}<span class="cal-add" aria-hidden="true">+</span></button>`}
      ${buys.map((b) => `<button type="button" class="ev wants" data-buy="${b.id}">${escapeHtml(b.name)}<br><span class="amt">£${money(b.amount)}</span></button>`).join("")}
      ${topups.map((t) => `<div class="cal-topup">${escapeHtml(names.get(t.profile_id) || "")} <span class="mono">£${money(t.left)}</span>${t.left < t.usual ? `<br><span class="muted tiny">usually £${money(t.usual)}</span>` : ""}</div>`).join("")}
    </div>`);
  }
  while (cells.length % 7) cells.push('<div class="cal-day out"></div>');
  return `<div class="scroll-x"><div class="cal">
    ${["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((w) => `<div class="cal-head">${w}</div>`).join("")}
    ${cells.join("")}</div></div>`;
}

// "£85.05 a week", or the range when weeks differ.
function weekly(rows) {
  const left = rows.map((t) => t.left);
  const low = Math.min(...left);
  const high = Math.max(...left);
  return high - low < 0.05 ? `£${money(low)}` : `£${money(low)} to £${money(high)}`;
}

function monthCards(view, month) {
  return `<div class="cards">${view.people.map((p) => {
    const rows = view.topups.filter((t) => t.month === month.key && t.profile_id === p.id);
    if (!rows.length) return "";
    const usual = sum(rows, (t) => t.usual);
    const left = sum(rows, (t) => t.left);
    return `<div class="card ${left < usual ? "status-check" : "status-ok"}">
      <div class="card-top"><span>${escapeHtml(p.name)}</span><span>each week</span></div>
      <div class="card-figure">${weekly(rows)}</div>
      <div class="card-note">${left < usual
        ? `£${money(round(usual - left))} of £${money(usual)} is going on planned buys, leaving £${money(left)}.`
        : `£${money(usual)} to spend, nothing planned.`}</div>
    </div>`;
  }).join("")}</div>`;
}

function buysTable(buys, names, months) {
  const month = new Map(months.map((m) => [m.key, m]));
  return `<div class="scroll-x"><table class="lt">
    <thead><tr><th>What</th><th>Buy on</th><th>Out of</th><th>Who's paying</th><th class="num">Price £</th><th class="num">Put in £</th><th class="num">To go £</th></tr></thead>
    <tbody>${buys.map((b) => `<tr class="clickable" data-buy="${b.id}">
      <td>${escapeHtml(b.name)}${b.items.length > 1 ? `<br><span class="muted tiny">${b.items.map((i) => `${escapeHtml(i.name)} ${money(i.amount)}`).join(", ")}</span>` : ""}
        ${b.runs_over || b.short ? '<br><span class="red tiny">More than those weeks can cover</span>' : ""}</td>
      <td class="mono">${b.date ? shortDate(b.date) : ""}${b.bought ? '<br><span class="pill ok">Bought</span>' : ""}</td>
      <td>${b.month && month.has(b.month) ? `${monthName(b.month)}${b.months > 1 ? ` and ${b.months - 1} more` : ""}` : shortDate(b.from)}</td>
      <td>${b.people.map((p) => `${escapeHtml(names.get(p.id) || "?")} <span class="mono">${money(p.part)}</span>`).join("<br>")}</td>
      <td class="num">${money(b.amount)}</td><td class="num">${money(sum(b.people, (p) => p.paid))}</td>
      <td class="num">${money(sum(b.people, (p) => p.to_go))}</td></tr>`).join("")}</tbody>
  </table></div>`;
}

export async function renderWants(el) {
  const [view, profiles, accounts] = await Promise.all([api.getWants(), api.getProfiles(), api.getAccounts()]);
  if (!view.people.length) {
    el.innerHTML = `<section class="section">${sectionHead(1, "Wants")}
      <div class="empty">Planned buys come out of weekly spending money. Give each person a share of the Wants in Settings, then add a weekly move to their card with an amount that works itself out.</div></section>`;
    return;
  }
  const names = new Map(profiles.map((p) => [p.id, p.name]));
  const first = view.open_months[0] || view.today;
  if (!shownMonth) shownMonth = (first > view.today ? first : view.today).slice(0, 7);
  const live = view.buys.filter((b) => !b.finished);
  const finished = view.buys.filter((b) => b.finished);

  const draw = () => {
    const month = view.months.find((m) => m.key.slice(0, 7) === shownMonth);
    const newest = view.months.length ? view.months[view.months.length - 1].key.slice(0, 7) : shownMonth;
    el.innerHTML = `
      <section class="section">
        ${sectionHead(1, monthName(shownMonth, true), `<div class="section-tools">
          <button type="button" class="btn" id="wn-prev" aria-label="Month before" ${shownMonth <= view.today.slice(0, 7) ? "disabled" : ""}>&larr;</button>
          <button type="button" class="btn" id="wn-next" aria-label="Month after" ${shownMonth >= newest ? "disabled" : ""}>&rarr;</button>
          <button type="button" class="btn btn-primary" id="wn-add">Plan a buy</button></div>`)}
        ${month ? `<p class="section-note">${monthName(month.key)}'s Wants run from ${shortDate(month.start)} to ${shortDate(month.end)}. A week that crosses payday counts towards the month most of it falls in.</p>${monthCards(view, month)}` : ""}
        ${calendar(view, shownMonth)}
        <p class="section-note">Press a day to plan a buy on it.</p>
      </section>
      <section class="section">
        ${sectionHead(2, "Planned buys")}
        ${live.length ? buysTable(live, names, view.months) : '<div class="empty">Nothing planned.</div>'}
      </section>
      ${finished.length ? `<section class="section">${sectionHead(3, "Bought and paid for")}${buysTable(finished, names, view.months)}</section>` : ""}`;
    const open = (extra) => openBuyModal({ view, profiles, accounts, ...extra });
    el.querySelector("#wn-prev").addEventListener("click", () => { shownMonth = addMonths(shownMonth, -1); draw(); });
    el.querySelector("#wn-next").addEventListener("click", () => { shownMonth = addMonths(shownMonth, 1); draw(); });
    el.querySelector("#wn-add").addEventListener("click", () => open({}));
    el.querySelectorAll("[data-day]").forEach((b) => b.addEventListener("click", () => open({ day: b.dataset.day })));
    el.querySelectorAll("[data-buy]").forEach((b) =>
      b.addEventListener("click", () => open({ existing: view.buys.find((x) => x.id === parseInt(b.dataset.buy, 10)) })));
  };
  draw();
}

// From another page's list or timeline.
export async function openBuyById(id) {
  const [view, profiles, accounts] = await Promise.all([api.getWants(), api.getProfiles(), api.getAccounts()]);
  const existing = view.buys.find((b) => b.id === id);
  if (existing) openBuyModal({ view, profiles, accounts, existing });
}

function itemRow(item = { name: "", amount: null }) {
  return `<div class="buy-item">
    <input data-item-name aria-label="Thing to buy" placeholder="What" value="${escapeHtml(item.name)}">
    <input data-item-amount aria-label="Price in pounds" class="num-input" inputmode="decimal" placeholder="0.00" value="${item.amount != null ? item.amount.toFixed(2) : ""}">
    <button type="button" class="btn btn-small" data-item-remove aria-label="Remove">&times;</button></div>`;
}

const number = (input) => {
  const raw = input.value.replace(/[£,\s]/g, "");
  return raw === "" ? NaN : Number(raw);
};

function openBuyModal({ view, profiles, accounts, existing = null, day = null }) {
  const house = profiles.find((p) => p.kind === "household");
  const usable = accounts.filter((a) => !a.private);
  const hub = usable.find((a) => a.profile_id === house.id && a.role === "bills") || usable[0];
  const accountId = existing ? existing.account_id : hub ? hub.id : null;
  // A buy part-way through keeps its own month on offer.
  const months = view.months.filter((m) => view.open_months.includes(m.key) || (existing && m.key === existing.month));
  const monthFor = (iso) => (months.find((m) => iso && m.start <= iso && iso <= m.end) || months[0] || {}).key;
  const startDay = existing ? existing.date : day || (months[0] && months[0].start > view.today ? months[0].start : view.today);
  const startMonth = existing ? existing.month : monthFor(startDay);
  const partOf = (id) => existing && existing.people.find((p) => p.id === id);

  openModal(`
    <h3>${existing ? "Change planned buy" : "Plan a buy"}</h3>
    <form class="form" novalidate>
      <label class="field">Name<input id="by-name" value="${existing ? escapeHtml(existing.name) : ""}" placeholder="New sofa"></label>
      <div class="form" id="by-items">${(existing ? existing.items : [undefined]).map((i) => itemRow(i)).join("")}</div>
      <div class="buy-total"><button type="button" class="btn btn-small" id="by-more">Add another thing</button><span>Total <b class="mono" id="by-total"></b></span></div>
      <div class="form-row">
        <label class="field">Buy it on<input id="by-date" type="date" value="${startDay || ""}"></label>
        <label class="field">Paid from<select id="by-account"><option value="">No account</option>
          ${usable.map((a) => `<option value="${a.id}" ${a.id === accountId ? "selected" : ""}>${escapeHtml(accountLabel(a.owner, a.name))}</option>`).join("")}</select></label>
      </div>
      <label class="check"><input type="checkbox" id="by-bought" ${existing && existing.bought ? "checked" : ""}> Already bought: the balance has this taken off</label>
      <div class="form-row">
        <label class="field">Out of which month<select id="by-month">
          ${months.map((m) => `<option value="${m.key}" ${m.key === startMonth ? "selected" : ""}>${monthLabel(m)}</option>`).join("")}</select></label>
        <label class="field">Spread over<select id="by-months">
          ${[1, 2, 3, 4, 5, 6].map((n) => `<option value="${n}" ${existing && existing.months === n ? "selected" : ""}>${n} month${n > 1 ? "s" : ""}</option>`).join("")}</select></label>
      </div>
      <h4 class="form-sub">Who's paying</h4>
      ${view.people.map((p) => `<div class="buy-person"><label class="check"><input type="checkbox" data-in="${p.id}" ${!existing || partOf(p.id) ? "checked" : ""}> ${escapeHtml(p.name)}</label>
        <input data-part="${p.id}" aria-label="${escapeHtml(p.name)}'s part in pounds" class="num-input" inputmode="decimal" value="${partOf(p.id) ? partOf(p.id).part.toFixed(2) : ""}"></div>`).join("")}
      <div><button type="button" class="btn btn-small" id="by-even">Split by share</button></div>
      <h4 class="form-sub">Left to spend each week</h4>
      <div id="by-preview" aria-live="polite"></div>
      <div id="by-feedback"></div>
      <div class="form-actions">
        ${existing ? '<button type="button" class="btn btn-danger" id="by-delete">Delete</button><span class="spacer"></span>' : ""}
        <button type="button" class="btn" id="by-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary" id="by-save">Save</button>
      </div>
    </form>`, (body) => {
    const $ = (s) => body.querySelector(s);
    const all = (s) => [...body.querySelectorAll(s)];
    // Parts follow the price until someone types their own.
    const total = () => sum(all("[data-item-amount]"), (i) => number(i) || 0);
    const evenParts = () => {
      const chosen = view.people.filter((p) => $(`[data-in="${p.id}"]`).checked);
      const useShares = chosen.every((p) => p.wants_share > 0);
      const weight = sum(chosen, (p) => (useShares ? p.wants_share * 100 : 100));
      let left = total();
      const out = {};
      chosen.forEach((p, i) => {
        out[p.id] = i === chosen.length - 1 ? left : round((total() * (useShares ? p.wants_share * 100 : 100)) / weight);
        left = round(left - out[p.id]);
      });
      return out;
    };
    let typed = false;
    if (existing) {
      const even = evenParts();
      typed = existing.people.some((p) => Math.abs((even[p.id] || 0) - p.part) > 0.011);
    }
    let monthPicked = !!existing;

    const refresh = () => {
      $("#by-total").textContent = `£${money(total())}`;
      if (!typed) {
        const even = evenParts();
        view.people.forEach((p) => { $(`[data-part="${p.id}"]`).value = even[p.id] != null ? even[p.id].toFixed(2) : ""; });
      }
      view.people.forEach((p) => { $(`[data-part="${p.id}"]`).disabled = !$(`[data-in="${p.id}"]`).checked; });
      schedulePreview();
    };

    const read = () => {
      const items = all(".buy-item")
        .map((r) => ({ name: r.querySelector("[data-item-name]").value.trim(), amount: number(r.querySelector("[data-item-amount]")) }))
        .filter((i) => i.name || !Number.isNaN(i.amount));
      const parts = {};
      view.people.forEach((p) => {
        if ($(`[data-in="${p.id}"]`).checked) parts[p.id] = number($(`[data-part="${p.id}"]`)) || 0;
      });
      return {
        id: existing ? existing.id : null, name: $("#by-name").value.trim(), items, date: $("#by-date").value,
        bought: $("#by-bought").checked, month: $("#by-month").value, months: parseInt($("#by-months").value, 10), parts,
        account_id: $("#by-account").value ? parseInt($("#by-account").value, 10) : null,
      };
    };

    let timer = null;
    let latest = 0;
    const box = $("#by-preview");
    const schedulePreview = () => {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        const mine = ++latest;
        const data = read();
        if (!total()) {
          box.innerHTML = '<p class="section-note">Put in a price to see what\'s left each week.</p>';
          return;
        }
        try {
          const r = await api.previewWant({ ...data, name: data.name || "Planned buy" });
          if (mine !== latest || !box.isConnected) return;
          box.innerHTML = previewTable(r, view.people);
        } catch (err) {
          if (mine === latest && box.isConnected) box.innerHTML = `<p class="section-note amber">${escapeHtml(err.message)}</p>`;
        }
      }, 250);
    };

    const guarded = async (fn) => {
      const save = $("#by-save");
      save.disabled = true;
      try {
        await fn();
        closeModal();
        notifyChange();
      } catch (err) {
        save.disabled = false;
        $("#by-feedback").innerHTML = `<div class="notice red">${escapeHtml(err.message)}</div>`;
      }
    };

    $("#by-more").addEventListener("click", () => {
      $("#by-items").insertAdjacentHTML("beforeend", itemRow());
      const names = all("[data-item-name]");
      names[names.length - 1].focus();
    });
    $("#by-items").addEventListener("click", (e) => {
      if (!e.target.closest("[data-item-remove]")) return;
      if (all(".buy-item").length > 1) e.target.closest(".buy-item").remove();
      else all(".buy-item input").forEach((i) => { i.value = ""; });
      refresh();
    });
    $("#by-even").addEventListener("click", () => { typed = false; refresh(); });
    body.querySelector("form").addEventListener("input", (e) => {
      if (e.target.dataset.part) typed = true;
      if (e.target.dataset.in) typed = false;
      if (e.target.id === "by-month") monthPicked = true;
      if (e.target.id === "by-date" && !monthPicked && monthFor(e.target.value)) $("#by-month").value = monthFor(e.target.value);
      refresh();
    });
    body.querySelector("form").addEventListener("submit", (e) => {
      e.preventDefault();
      const data = read();
      guarded(() => (existing ? api.updateWant(existing.id, data) : api.createWant(data)));
    });
    $("#by-cancel").addEventListener("click", closeModal);
    if (existing) {
      $("#by-delete").addEventListener("click", (e) => {
        if (e.target.dataset.armed) guarded(() => api.deleteWant(existing.id));
        else {
          e.target.dataset.armed = "1";
          e.target.textContent = "Click again to delete";
        }
      });
    }
    refresh();
  }, { wide: true });
}

function previewTable({ buy, topups }, people) {
  const paying = people.filter((p) => buy.people.some((x) => x.id === p.id));
  const dates = [...new Set(topups.map((t) => t.date))];
  const warn = buy.short
    ? `Too much: £${money(buy.short)} would never be covered.`
    : buy.runs_over ? `Those weeks can't cover it all, so it runs on until ${shortDate(buy.last)}. Spread it over more months.` : "";
  return `${warn ? `<div class="notice red">${warn}</div>` : ""}
    <div class="scroll-x"><table class="lt"><thead><tr><th>Top-up</th>${paying.map((p) => `<th class="num">${escapeHtml(p.name)} £</th>`).join("")}</tr></thead>
    <tbody>${dates.map((d) => `<tr><td class="mono">${shortDate(d)}</td>${paying.map((p) => {
      const t = topups.find((x) => x.date === d && x.profile_id === p.id);
      return `<td class="num">${t ? `<b class="${t.left <= 0 ? "red" : ""}">${money(t.left)}</b> <span class="muted tiny">of ${money(t.usual)}</span>` : ""}</td>`;
    }).join("")}</tr>`).join("")}</tbody></table></div>`;
}
