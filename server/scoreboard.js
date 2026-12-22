// The agents' paper profit next to the S&P 500, for the top of the page.
// Reads the file the "Paper scoreboard" workflow saves and passes on only the comparison itself:
// never balances, share counts, positions or order ids.
const number = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : null);

function publicScore(raw) {
  const days = (Array.isArray(raw?.days) ? raw.days : []).map((d) => ({
    date: /^\d{4}-\d{2}-\d{2}$/.test(d?.date) ? d.date : null,
    profit: number(d?.book_pnl_usd), agents: number(d?.book_pct), spy: number(d?.spy_pct),
  })).filter((d) => Object.values(d).every((v) => v !== null));
  const updated = Date.parse(raw?.generated_at), budget = number(raw?.budget_usd);
  if (days.length < 2 || !Number.isFinite(updated) || !budget) return null;
  const fund = (Array.isArray(raw.positions) ? raw.positions : []).find((p) => p?.symbol === 'SPY');
  const share = fund ? number(fund.value) / (budget + days[days.length - 1].profit) : 0;
  return {
    updated, budget, days: days.slice(-60), start: days[0].date,
    final: raw.today_priced_at === 'close', // false while the market is still open
    indexShare: Math.max(0, Math.min(1, share)),
  };
}

// load: () => Promise<value>. Keeps the last good value when a load fails, and loads at most every `minutes`.
function cached(name, load, minutes, now = Date.now) {
  let value = null, nextLoad = 0, pending = null;
  return async function current() {
    if (now() < nextLoad) return value;
    pending ||= (async () => {
      try {
        value = await load();
        nextLoad = now() + minutes * 60000;
      } catch (e) {
        console.error(`${name} read failed:`, e.message);
        nextLoad = now() + 60000;
      } finally { pending = null; }
    })();
    await pending;
    return value;
  };
}

const scoreReader = (read, now) => cached('Scoreboard', async () => {
  const score = publicScore(JSON.parse(await read()));
  if (!score) throw new Error('unexpected scoreboard file');
  return score;
}, 5, now);

module.exports = { publicScore, scoreReader, cached };
