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

// read: () => Promise<string>. Keeps the last good score when a read fails.
function scoreReader(read, now = Date.now) {
  let score = null, nextRead = 0, pending = null;
  return async function current() {
    if (now() < nextRead) return score;
    pending ||= (async () => {
      try {
        const fresh = publicScore(JSON.parse(await read()));
        if (!fresh) throw new Error('unexpected scoreboard file');
        score = fresh;
        nextRead = now() + 5 * 60000;
      } catch (e) {
        console.error('Scoreboard read failed:', e.message);
        nextRead = now() + 60000;
      } finally { pending = null; }
    })();
    await pending;
    return score;
  };
}

module.exports = { publicScore, scoreReader };
