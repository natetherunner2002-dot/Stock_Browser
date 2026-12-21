// Works out whether the agents are still checking in. Shared by the web page and its tests.
//
// On every day the US stock market opens, the team posts a pre-market round in the morning and its
// results after the close. Missing the morning round means the agents have stopped ("down").
// Missing only the after-close results is a softer warning ("late"). Weekends and market holidays
// have no check-ins, so silence on those days is normal.
const MORNING = { from: 4 * 60, due: 10 * 60 + 30 }; // minutes after midnight, New York time
const EVENING = { from: 12 * 60, due: 18 * 60 + 30 };

const nyParts = new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', hourCycle: 'h23',
  year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric', second: 'numeric' });
function newYork(ts) {
  const p = {};
  for (const { type, value } of nyParts.formatToParts(ts)) p[type] = Number(value);
  return p;
}
// The moment when New York clocks show this time on this calendar day (a UTC-midnight Date).
function nyTime(day, minutes) {
  const wall = day.getTime() + minutes * 60000;
  const p = newYork(wall);
  const shown = Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second);
  return wall + (wall - shown);
}

const utc = (y, m, d) => new Date(Date.UTC(y, m - 1, d));
const addDays = (day, n) => new Date(day.getTime() + n * 86400000);
function nthMonday(y, m, n) {
  const first = utc(y, m, 1);
  return addDays(first, ((8 - first.getUTCDay()) % 7) + (n - 1) * 7);
}
function goodFriday(y) { // two days before Easter Sunday (anonymous Gregorian algorithm)
  const a = y % 19, b = Math.floor(y / 100), c = y % 100;
  const h = (19 * a + b - Math.floor(b / 4) - Math.floor((b - Math.floor((b + 8) / 25) + 1) / 3) + 15) % 30;
  const l = (32 + 2 * (b % 4) + 2 * Math.floor(c / 4) - h - (c % 4)) % 7;
  const m = Math.floor((a + 11 * h + 22 * l) / 451), n = h + l - 7 * m + 114;
  return addDays(utc(y, Math.floor(n / 31), (n % 31) + 1), -2);
}
function holidays(y) {
  const observed = (day) => addDays(day, { 6: -1, 0: 1 }[day.getUTCDay()] || 0);
  const newYear = utc(y, 1, 1);
  const days = [
    newYear.getUTCDay() === 0 ? addDays(newYear, 1) : newYear, // a Saturday New Year's Day is not moved
    nthMonday(y, 1, 3), nthMonday(y, 2, 3), goodFriday(y),
    addDays(nthMonday(y, 6, 1), -7), // Memorial Day: the last Monday in May
    observed(utc(y, 6, 19)), observed(utc(y, 7, 4)), nthMonday(y, 9, 1),
    addDays(utc(y, 11, 1), ((11 - utc(y, 11, 1).getUTCDay()) % 7) + 21), // Thanksgiving: 4th Thursday
    observed(utc(y, 12, 25)),
  ];
  return new Set(days.map((d) => d.getTime()));
}
function isTradingDay(day) {
  const weekday = day.getUTCDay();
  return weekday > 0 && weekday < 6 && !holidays(day.getUTCFullYear()).has(day.getTime());
}

// The most recent check-in that should already have happened: { from, due } as timestamps.
function lastCheckIn(now, slot) {
  const p = newYork(now);
  for (let day = utc(p.year, p.month, p.day); ; day = addDays(day, -1)) {
    if (isTradingDay(day) && nyTime(day, slot.due) <= now) return { from: nyTime(day, slot.from), due: nyTime(day, slot.due) };
  }
}

// lastSeen: when the team last posted anything, or null if it never has.
function teamStatus(lastSeen, now = Date.now()) {
  if (!lastSeen) return { level: 'unknown' };
  const morning = lastCheckIn(now, MORNING), evening = lastCheckIn(now, EVENING);
  if (lastSeen < morning.from) return { level: 'down', due: morning.due };
  if (lastSeen < evening.from) return { level: 'late', due: evening.due };
  return { level: 'ok' };
}

if (typeof module !== 'undefined') module.exports = { teamStatus, isTradingDay };
if (typeof window !== 'undefined') window.teamStatus = teamStatus;
