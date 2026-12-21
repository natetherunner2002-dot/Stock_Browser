// While a position is held, Taylor re-posts the same "open" event every couple of minutes.
// Keep the first (when it opened) and the newest (it is still held); the ones between only push
// real activity out of the per-agent history.
const same = (a, b) => a.status === b.status && a.reason === b.reason && a.symbol === b.symbol && a.side === b.side && a.qty === b.qty;

function historyKeeper(history) {
  const trades = new Map(); // trade id -> { last, repeat }: its newest event, and whether that one is a repeat
  return {
    // Call before pushing ev. Removes the repeat that ev supersedes; true if it removed one.
    dropRepeat(ev) {
      if (ev.type !== 'trade') return false;
      const seen = trades.get(ev.id);
      const repeat = Boolean(seen) && ev.status === 'open' && ev.agent === seen.last.agent && same(ev, seen.last);
      const drop = repeat && seen.repeat;
      if (drop) history.splice(history.lastIndexOf(seen.last), 1);
      trades.set(ev.id, { last: ev, repeat });
      return drop;
    },
    // Call when an event leaves the history for another reason.
    forget(ev) {
      if (trades.get(ev.id)?.last === ev) trades.delete(ev.id);
    },
    clear() { trades.clear(); },
  };
}

module.exports = { historyKeeper };
