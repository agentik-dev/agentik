// The band's offline tests (mod-r1 §7 criterion 6, packet M1 ruling 7), run by
// `claude plugin test plugin`, which runs no model: the host's process, files and clock faked.
import { test, expect, mock } from 'claude-code/testing'
import { register, admissionLine, mixPart, subCount, spendPart, DRAFT_RESTORED, heldWord, respawnPart } from './session'

const DIR = '/state/sessions/sess-1'
// A drawn line's text: a Text's children, the coloured parts (cd1) with the plain ones.
const textOf = (n: any): string => typeof n === 'string' ? n : (n?.children ?? []).map(textOf).join('')
const NOW = Date.parse('2026-10-12T12:00:00+00:00')
const METER = JSON.stringify({ pct_context: 62.4, pct_turns: 31, zone: 'notice', ts: '2026-10-12T11:59:30+00:00' })
const OLD = JSON.stringify({ pct_context: 62.4, pct_turns: 31, zone: 'notice', ts: '2026-10-12T11:57:00+00:00' })
const PROPS = (columns: number, hasSurvey = false) => ({ component: 'AbovePrompt', surface: 'terminal',
  props: { hasSurvey, bodyColumns: columns, scroll: { offset: 0, bodyRows: 3 } } })

// The one fixture both twins read (packet S27b ruling 7): tests/test_band.py reads these
// two lines and NOW above, and asserts Python's band_line gives BAND_LINE for BAND at NOW.
const BAND = '{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}'
const BAND_LINE = '5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · 1 deferred · 7d 41%'
// The weekly reset bounds the horizon (the owner, 2026-10-14): `week resets`, then the 5h reset.
const BAND_WEEK = '{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T15:30:00+00:00", "until": "2026-10-12T13:17:00+00:00", "bound": "seven_day", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}'
const BAND_WEEK_LINE = '5h 72% → 91% · week resets 13:17 (1h17), 5h 15:30 · helpers 3/5 · 1 deferred · 7d 41%'
const BAND_JSON = '/state/admission/band.json'
// Two logins on one Mac (packet S35): each session draws its own account's band; an id with
// no account draws the top level, BAND_LINE. tests/test_s35.py reads these two lines too.
const BAND_TWO = '{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "accounts": {"2026-10-17T05:00Z": {"P": 40, "peak": 55.2, "ceiling": 97, "resetsAt": "2026-10-12T14:30:00+00:00", "until": "2026-10-12T14:30:00+00:00", "bound": "five_hour", "running": 1, "room": 9, "deferred": 0, "P7": 81, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, "2026-10-21T22:00Z": {"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}}, "sessions": {"sess-1": "2026-10-17T05:00Z", "sess-2": "2026-10-21T22:00Z"}}'
const BAND_TWO_LINE = '5h 40% → 55% · resets 14:30 (2h30) · helpers 1/10 · 7d 81%'
// A login with no five-hour window (packet S43 ruling 3): its line, with no countdown, no
// ceiling and no room; the same entry with no week reading; and the corners, [entry, line]
// each. tests/test_window_mode.py reads these lines too.
const BAND_NONE = '{"window": "none", "slot": "Fri-1300Z", "P": null, "peak": null, "room": null, "P7": 62, "ceiling_7d": 97, "resetsAt": "2026-10-16T13:00:00+00:00", "until": "2026-10-16T13:00:00+00:00", "bound": "seven_day", "running": 3, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}'
const BAND_NONE_LINE = 'no 5h window · 7d 62% · week resets Fri 13:00 (4d1h) · 3 helpers'
const BAND_NONE_BARE = '{"window": "none", "slot": null, "P": null, "peak": null, "room": null, "P7": null, "ceiling_7d": 97, "resetsAt": null, "until": null, "bound": "seven_day", "running": 3, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}'
const BAND_NONE_BARE_LINE = 'no 5h window · 3 helpers'
// Packet S51: a five-hour login before its first five-hour reading keeps its week.
const BAND_WEEK_ONLY = '{"window": "five_hour", "slot": "Mon-1500Z", "P": null, "peak": null, "room": null, "P7": 3, "ceiling_7d": 97, "resetsAt": "2026-10-19T15:00:00+00:00", "until": "2026-10-19T15:00:00+00:00", "bound": "seven_day", "running": 0, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}'
const BAND_WEEK_ONLY_LINE = '5h no reading · 7d 3% · week resets Mon 15:00 (7d3h) · 0 helpers'
const BAND_NONE_CASES = '[[{"window": "none", "until": "2026-10-16T13:00:00+00:00", "resetsAt": "2026-10-17T09:00:00+00:00"}, "no 5h window · week resets Fri 13:00 (4d1h)"], [{"window": "none", "resetsAt": "2026-10-17T09:00:00+00:00"}, "no 5h window · week resets Sat 09:00 (4d21h)"], [{"window": "none", "until": "soon", "resetsAt": "2026-10-17T09:00:00+00:00"}, "no 5h window · week resets Sat 09:00 (4d21h)"], [{"window": "none", "until": "soon", "resetsAt": 7}, "no 5h window"], [{"window": "none", "until": "2026-10-16T13:00:00"}, "no 5h window"], [{"window": "none", "until": "2026-02-31T13:00:00+00:00"}, "no 5h window"], [{"window": "none", "until": "0000-03-01T13:00:00+00:00"}, "no 5h window"], [{"window": "none", "until": "2026-10-17T00:30:00+14:00"}, "no 5h window · week resets Sat 00:30 (3d22h)"], [{"window": "none", "until": "2026-10-16T23:30:00-07:00"}, "no 5h window · week resets Fri 23:30 (4d18h)"], [{"window": "none", "until": "2026-10-16T13:00Z"}, "no 5h window · week resets Fri 13:00 (4d1h)"], [{"window": "none", "until": "2028-02-29T13:00:00+00:00"}, "no 5h window · week resets Tue 13:00 (505d1h)"], [{"window": "none", "until": "2100-03-01T13:00:00+00:00"}, "no 5h window · week resets Mon 13:00 (26803d1h)"], [{"window": "none", "P": 72, "peak": 91, "ceiling": 97, "room": 2, "deferred": 1, "P7": 41, "resetsAt": "2026-10-16T13:00:00+00:00", "bound": "five_hour"}, "no 5h window · 7d 41% · week resets Fri 13:00 (4d1h)"], [{"window": "none", "P7": 61.5}, "no 5h window · 7d 62%"], [{"window": "none", "P7": "62"}, "no 5h window"], [{"window": "none", "P7": true}, "no 5h window"], [{"window": "none", "running": 1}, "no 5h window · 1 helper"], [{"window": "none", "running": 0}, "no 5h window · 0 helpers"], [{"window": "none", "mode": "enforce"}, "no 5h window"], [{"window": "none", "at": "2026-10-12T11:58:00+00:00"}, "no 5h window"], [{"window": "none", "at": "2026-10-12T11:57:00+00:00"}, "no 5h window · 180s old"], [{"window": "none", "P7": 62, "until": "2026-10-16T13:00:00+00:00", "running": 3, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, "no 5h window · 7d 62% · week resets Fri 13:00 (4d1h) · 3 helpers"], [{"window": "none"}, "no 5h window"], [{"window": "none", "P7": 62, "until": "2026-10-16T13:00:00+00:00", "running": 3, "demand": {"band": "avoid", "until": "2026-10-16T12:00:00+00:00", "next": {"good": "2026-10-16T18:00:00+00:00", "best": "2026-10-16T15:00:00+00:00"}}}, "no 5h window · 7d 62% · week resets Fri 13:00 (4d1h) · 3 helpers"], [{"window": "none", "at": "2026-10-12T12:00:00+00:00"}, "no 5h window"], [{"window": "none", "at": "2026-10-11T12:00:00+00:00"}, "no 5h window · 86400s old"], [{"window": "none", "at": "soon"}, "no 5h window"], [{"window": "five_hour", "P": 72, "peak": 91, "ceiling": 97, "resetsAt": "2026-10-12T14:05:00+00:00", "until": "2026-10-12T14:05:00+00:00", "bound": "five_hour"}, "5h 72% → 91% · resets 14:05 (2h05)"], [{"P": 72, "peak": 91, "ceiling": 97, "resetsAt": "2026-10-12T14:05:00+00:00", "until": "2026-10-12T14:05:00+00:00", "bound": "five_hour"}, "5h 72% → 91% · resets 14:05 (2h05)"], [{"P": null, "bound": "seven_day", "until": "2026-10-16T13:00:00+00:00"}, "5h no reading · week resets 13:00 (97h00)"]]'

// Packet S53, NICE n15: the mix's part, [entry, line] each, at NOW: on, a reset drawn with
// `until` ahead, phase 1, `until` past, no resets count, a date that does not exist, malformed
// figures, past 1e21, no points, mix absent or malformed, a none entry, a five-hour one.
// tests/test_s53_n15.py reads this line and asserts Python's band_line gives each.
const MIX_CASES = '[[{"P7": 40, "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "shares": {"fable": 3, "opus": 1}, "next": "opus", "reset": false, "resets_left": 0, "until": null, "phase": {"n": 0, "since": "2026-10-12T00:00:00+00:00", "drops": []}}}, "5h no reading · 7d 40%"], [{"P7": 60, "mix": {"points": {"fable": 49.4, "opus": 11}, "budgets": {"fable": 50, "opus": 50}, "shares": {"fable": 3, "opus": 1}, "next": "fable", "reset": true, "resets_left": 2, "until": "2026-10-16T18:00:00+00:00", "phase": {"n": 0, "since": "2026-10-12T00:00:00+00:00", "drops": []}}}, "5h no reading · 7d 60% · reset now · resets 2 by Fri 18:00"], [{"P7": 26, "mix": {"points": {"fable": 0.5, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "shares": {"fable": 3, "opus": 1}, "next": "fable", "reset": false, "resets_left": 1, "until": null, "phase": {"n": 1, "since": "2026-10-12T09:00:00+00:00", "drops": [{"at": "2026-10-12T09:00:00+00:00", "from": 75, "to": 26, "fable_est": 49}]}}}, "5h no reading · 7d 26% · resets 1"], [{"P7": 26, "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "shares": {"fable": 3, "opus": 1}, "next": "opus", "reset": false, "resets_left": 1, "until": "2026-10-12T11:00:00+00:00", "phase": {"n": 0, "since": "2026-10-12T00:00:00+00:00", "drops": []}}}, "5h no reading · 7d 26% · resets 1"], [{"P7": 26, "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "shares": {"fable": 3, "opus": 1}, "next": "opus", "reset": false, "resets_left": null, "until": "2026-10-16T18:00Z", "phase": {"n": 0, "since": "2026-10-12T00:00:00+00:00", "drops": []}}}, "5h no reading · 7d 26% · by Fri 18:00"], [{"P7": 26, "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "shares": {"fable": 3, "opus": 1}, "next": "opus", "reset": false, "resets_left": 0, "until": "2026-02-31T18:00:00+00:00", "phase": {"n": 0, "since": "2026-10-12T00:00:00+00:00", "drops": []}}}, "5h no reading · 7d 26%"], [{"P7": 26, "mix": {"points": {"fable": true, "opus": "9"}, "budgets": {"fable": 50, "opus": "50", "sonnet": 20, "haiku": null}, "shares": {"fable": 3, "opus": 1}, "next": "gpt", "reset": "yes", "resets_left": 0, "until": null, "phase": {"n": 0, "since": "2026-10-12T00:00:00+00:00", "drops": []}}}, "5h no reading · 7d 26%"], [{"P7": 26, "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"x": 1}, "shares": {"fable": 3, "opus": 1}, "next": null, "reset": false, "resets_left": -0.4, "until": null, "phase": {"n": 0, "since": "2026-10-12T00:00:00+00:00", "drops": []}}}, "5h no reading · 7d 26%"], [{"P7": 26, "mix": {"points": {"fable": 1e+22, "opus": 1e+300}, "budgets": {"fable": 50, "opus": 50}, "shares": {"fable": 3, "opus": 1}, "next": "opus", "reset": false, "resets_left": 1e+21, "until": null, "phase": {"n": 0, "since": "2026-10-12T00:00:00+00:00", "drops": []}}}, "5h no reading · 7d 26% · resets 1000000000000000000000"], [{"P7": 0, "mix": {"points": null, "budgets": null, "shares": {"fable": 3, "opus": 1}, "next": null, "reset": false, "resets_left": 2, "until": null, "phase": null}}, "5h no reading · 7d 0%"], [{"P7": 26, "mix": {}}, "5h no reading · 7d 26%"], [{"P7": 26}, "5h no reading · 7d 26%"], [{"P7": 26, "mix": null}, "5h no reading · 7d 26%"], [{"P7": 26, "mix": "on"}, "5h no reading · 7d 26%"], [{"P7": 26, "mix": [{"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "shares": {"fable": 3, "opus": 1}, "next": "opus", "reset": false, "resets_left": 0, "until": null, "phase": {"n": 0, "since": "2026-10-12T00:00:00+00:00", "drops": []}}]}, "5h no reading · 7d 26%"], [{"P7": 26, "mix": 7}, "5h no reading · 7d 26%"], [{"P7": 26, "mix": {"points": [30], "budgets": {"fable": 50, "opus": 50}, "shares": {"fable": 3, "opus": 1}, "next": "opus", "reset": false, "resets_left": 0, "until": null, "phase": {"n": 0, "since": "2026-10-12T00:00:00+00:00", "drops": []}}}, "5h no reading · 7d 26%"], [{"window": "none", "P7": 62, "until": "2026-10-16T13:00:00+00:00", "running": 3, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "shares": {"fable": 3, "opus": 1}, "next": "opus", "reset": false, "resets_left": 2, "until": "2026-10-16T12:00:00+00:00", "phase": {"n": 0, "since": "2026-10-12T00:00:00+00:00", "drops": []}}}, "no 5h window · 7d 62% · resets 2 by Fri 12:00 · week resets Fri 13:00 (4d1h) · 3 helpers"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "shares": {"fable": 3, "opus": 1}, "next": "opus", "reset": false, "resets_left": 0, "until": null, "phase": {"n": 0, "since": "2026-10-12T00:00:00+00:00", "drops": []}}}, "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · 1 deferred · 7d 41%"]]'

// Packet pl1: the owner's state at NOW and its line, with no mix shares, `next`, band or mode's
// word. tests/test_pl1_prompt_line.py reads these two lines and asserts Python draws the same.
const PL1_OWNER = '{"window": "none", "P7": 61, "until": "2026-10-16T13:00:00+00:00", "bound": "seven_day", "running": 14, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "mix": {"points": {"fable": 33, "opus": 27}, "budgets": {"fable": 50, "opus": 50}, "next": "fable", "reset": false, "resets_left": 1, "until": null}}'
const PL1_OWNER_LINE = 'no 5h window · 7d 61% · resets 1 · week resets Fri 13:00 (4d1h) · 14 helpers'

// Packet pl2: [entry, now, line] each, at its own now: the owner's entry, no ceiling, the
// count from 1, the week's reset with its time left, `helpers n/m`, the deferred from 1.
// tests/test_pl2_line_dynamic.py holds the same cases and asserts Python draws each line.
const PL2_CASES = '[[{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 5, "room": 0, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-25T07:00:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 0, "until": null}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · helpers 5/5 · 5 deferred · 7d 41% · week resets Wed 07:00 (5d4h)"], [{"window": "none", "P": null, "peak": null, "room": null, "P7": 62, "ceiling_7d": 97, "resetsAt": "2026-11-25T07:00:00+00:00", "until": "2026-11-25T07:00:00+00:00", "bound": "seven_day", "running": 3, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "ceiling": 97}, "2026-11-20T02:48:00+00:00", "no 5h window · 7d 62% · week resets Wed 07:00 (5d4h) · 3 helpers"], [{"window": "five_hour", "P": null, "peak": null, "room": null, "P7": 3, "ceiling_7d": 97, "resetsAt": "2026-11-25T07:00:00+00:00", "until": "2026-11-25T07:00:00+00:00", "bound": "seven_day", "running": 3, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "ceiling": null}, "2026-11-20T02:48:00+00:00", "5h no reading · 7d 3% · week resets Wed 07:00 (5d4h) · 3 helpers"], [{"window": "five_hour", "P": null, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 5, "room": 0, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-25T07:00:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 0, "until": null}}, "2026-11-20T02:48:00+00:00", "5h no reading · resets 07:27 (4h39) · helpers 5/5 · 5 deferred · 7d 41% · week resets Wed 07:00 (5d4h)"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 5, "room": 0, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-25T07:00:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 0, "until": "2026-11-21T02:48:00+00:00"}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · helpers 5/5 · 5 deferred · 7d 41% · week resets Wed 07:00 (5d4h)"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 5, "room": 0, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-25T07:00:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 2, "until": null}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · helpers 5/5 · 5 deferred · 7d 41% · resets 2 · week resets Wed 07:00 (5d4h)"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 5, "room": 0, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-25T07:00:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 2, "until": "2026-11-21T18:00:00+00:00"}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · helpers 5/5 · 5 deferred · 7d 41% · resets 2 by Sat 18:00 · week resets Wed 07:00 (5d4h)"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 5, "room": 0, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-25T07:00:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": true, "resets_left": 0, "until": null}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · helpers 5/5 · 5 deferred · 7d 41% · reset now · week resets Wed 07:00 (5d4h)"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 5, "room": 0, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-25T07:00:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": null, "until": "2026-11-21T18:00:00+00:00"}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · helpers 5/5 · 5 deferred · 7d 41% · by Sat 18:00 · week resets Wed 07:00 (5d4h)"], [{"window": "none", "P": null, "peak": null, "room": null, "P7": 62, "ceiling_7d": 97, "resetsAt": "2026-11-25T07:00:00+00:00", "until": "2026-11-25T07:00:00+00:00", "bound": "seven_day", "running": 3, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 0, "until": "2026-11-21T02:48:00+00:00"}}, "2026-11-20T02:48:00+00:00", "no 5h window · 7d 62% · week resets Wed 07:00 (5d4h) · 3 helpers"], [{"window": "none", "P": null, "peak": null, "room": null, "P7": 62, "ceiling_7d": 97, "resetsAt": "2026-11-25T07:00:00+00:00", "until": "2026-11-25T07:00:00+00:00", "bound": "seven_day", "running": 3, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 2, "until": null}}, "2026-11-20T02:48:00+00:00", "no 5h window · 7d 62% · resets 2 · week resets Wed 07:00 (5d4h) · 3 helpers"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 5, "room": 0, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": null, "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 0, "until": null}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · helpers 5/5 · 5 deferred · 7d 41%"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 5, "room": 0, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 0, "until": null}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · helpers 5/5 · 5 deferred · 7d 41%"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 5, "room": 0, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "Wednesday", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 0, "until": null}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · helpers 5/5 · 5 deferred · 7d 41%"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T04:53:00+00:00", "bound": "seven_day", "running": 5, "room": 0, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-20T04:53:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 0, "until": null}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · week resets 04:53 (2h05), 5h 07:27 · helpers 5/5 · 5 deferred · 7d 41%"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 5, "room": 0, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-25T07:00:00+00:00"}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · helpers 5/5 · 5 deferred · 7d 41% · week resets Wed 07:00 (5d4h)"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 5, "room": 0, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-21T02:48:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 0, "until": null}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · helpers 5/5 · 5 deferred · 7d 41% · week resets Sat 02:48 (1d0h)"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 5, "room": 0, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-21T02:47:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 0, "until": null}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · helpers 5/5 · 5 deferred · 7d 41% · week resets Sat 02:47 (23h59)"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 5, "room": 0, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-20T02:18:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 0, "until": null}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · helpers 5/5 · 5 deferred · 7d 41% · week resets Fri 02:18 (0h00)"], [{"window": "none", "P": null, "peak": null, "room": null, "P7": 62, "ceiling_7d": 97, "resetsAt": "2026-11-25T07:00:00+00:00", "until": "2026-11-20T02:18:00+00:00", "bound": "seven_day", "running": 3, "mode": "observe", "at": "2026-11-20T02:48:00+00:00"}, "2026-11-20T02:48:00+00:00", "no 5h window · 7d 62% · week resets Fri 02:18 (0h00) · 3 helpers"], [{"window": "none", "P": null, "peak": null, "room": null, "P7": 62, "ceiling_7d": 97, "resetsAt": "2026-11-20T07:18:00+00:00", "until": null, "bound": "seven_day", "running": 3, "mode": "observe", "at": "2026-11-20T02:48:00+00:00"}, "2026-11-20T02:48:00+00:00", "no 5h window · 7d 62% · week resets Fri 07:18 (4h30) · 3 helpers"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 0, "room": 6, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-25T07:00:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 0, "until": null}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · helpers 0/6 · 5 deferred · 7d 41% · week resets Wed 07:00 (5d4h)"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 3, "room": null, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-25T07:00:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 0, "until": null}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · 3 helpers · 5 deferred · 7d 41% · week resets Wed 07:00 (5d4h)"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 1, "room": null, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-25T07:00:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 0, "until": null}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · 1 helper · 5 deferred · 7d 41% · week resets Wed 07:00 (5d4h)"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": null, "room": 4, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-25T07:00:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 0, "until": null}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · 5 deferred · 7d 41% · week resets Wed 07:00 (5d4h)"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 5, "room": 0, "deferred": 0, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-25T07:00:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 0, "until": null}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · helpers 5/5 · 7d 41% · week resets Wed 07:00 (5d4h)"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 2, "room": 99, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:48:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-25T07:00:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 0, "until": null}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · helpers 2/101 · 5 deferred · 7d 41% · week resets Wed 07:00 (5d4h)"], [{"window": "five_hour", "P": 23, "peak": 192, "ceiling": 97, "resetsAt": "2026-11-20T07:27:30+00:00", "until": "2026-11-20T07:27:30+00:00", "bound": "five_hour", "running": 5, "room": 0, "deferred": 5, "P7": 41, "mode": "observe", "at": "2026-11-20T02:45:00+00:00", "slot": "Wed-0700Z", "week_resets": "2026-11-25T07:00:00+00:00", "mix": {"points": {"fable": 30, "opus": 10}, "budgets": {"fable": 50, "opus": 50}, "next": "opus", "reset": false, "resets_left": 0, "until": null}}, "2026-11-20T02:48:00+00:00", "5h 23% → 192% · resets 07:27 (4h39) · helpers 5/5 · 5 deferred · 7d 41% · week resets Wed 07:00 (5d4h) · 180s old"]]'

// The mod calls under its own root (design/04 §2): this plugin's, as the test engine mounts it.
const ROOT = new URL('..', import.meta.url).pathname.replace(/\/$/, '')
const BIN = `${ROOT}/bin/agentik-session`
const ARGV = [BIN, 'mod', 'start', '--session', 'sess-1']
const NO_METER = 'session: no meter · agentik-session doctor'

const band = async (t: any, on: any, files: Record<string, string>, columns = 120, ran = 0,
                    legacy = true) => {
  mock.env(on, legacy ? { AGENTIK_LEGACY_ABOVE_PROMPT: '1' } : {})
  on('session.start', ($: any, e: any) => e)
  on('session.id', () => ({ value: 'sess-1' }))
  on('process.run', ($: any, e: any) => ({ value: { code: JSON.stringify(e.argv) === JSON.stringify(ARGV) ? ran : 9, stdout: ran === 0 ? JSON.stringify({ dir: DIR }) : '', stderr: '' } }))
  on('fs.read', ($: any, e: any) => {
    if (!(e.path in files)) throw new Error(`ENOENT ${e.path}`)
    return { value: files[e.path] }
  })
  on('clock.now', () => ({ value: NOW }))
  on('clock.sleep', () => new Promise(() => {}))
  on('ui.invalidate', () => ({ value: undefined }))
  await t.session.start({ cwd: '/repo' })
  const tree: any = await t.ui.render(PROPS(columns))
  return textOf(tree.children[0])
}

test('the band reads ctx, turns and the zone from meter.json', async (t: any, on: any) => {
  expect(await band(t, on, { [`${DIR}/meter.json`]: METER })).toBe('session: ctx 62% · turns 31% · notice')
})

test('no meter.json: no meter, and where to look', async (t: any, on: any) => {
  expect(await band(t, on, {})).toBe('session: no meter · agentik-session doctor')
})

test('mod start failing: no meter', async (t: any, on: any) => {
  expect(await band(t, on, { [`${DIR}/meter.json`]: METER }, 120, 1)).toBe('session: no meter · agentik-session doctor')
})

test('meter.json past 120 s: its age', async (t: any, on: any) => {
  expect(await band(t, on, { [`${DIR}/meter.json`]: OLD })).toBe('session: ctx 62% · turns 31% · notice · 180s old')
})

test('the line fits bodyColumns', async (t: any, on: any) => {
  const line = await band(t, on, { [`${DIR}/meter.json`]: OLD, [`${DIR}/respawn.json`]: '{}' }, 30)
  expect(line.length).toBeLessThanOrEqual(30)
  expect(line).toStartWith('session: ctx 62%')
})

test('respawn.json present: respawn marked', async (t: any, on: any) => {
  expect(await band(t, on, { [`${DIR}/meter.json`]: METER, [`${DIR}/respawn.json`]: '{}' }))
    .toBe('session: ctx 62% · turns 31% · notice · respawn marked')
})

// ---- Packet rc1 R3: a chained marker no confirm follows reads `respawn unconfirmed` ----
const WRITTEN = 1791806370.25
const MARK_CHAIN = JSON.stringify({ session: 'sess-1', charter: '/w/c.md', charter_sha256: '0'.repeat(64), written: WRITTEN, chain: 'net' })
const MARK_NO_CHAIN = JSON.stringify({ session: 'sess-1', charter: '/w/c.md', charter_sha256: '0'.repeat(64), written: WRITTEN, chain: null })
const CONFIRM = (at: number) => JSON.stringify({ at, marker_sha256: '0'.repeat(64) })
const MARKED = 'session: ctx 62% · turns 31% · notice · respawn marked'
const UNCONFIRMED = 'session: ctx 62% · turns 31% · notice · respawn unconfirmed'

test('a chained marker and no confirm: respawn unconfirmed', async (t: any, on: any) => {
  expect(await band(t, on, { [`${DIR}/meter.json`]: METER, [`${DIR}/respawn.json`]: MARK_CHAIN }))
    .toBe(UNCONFIRMED)
})

test('a chained marker and a confirm at its written: respawn marked', async (t: any, on: any) => {
  expect(await band(t, on, { [`${DIR}/meter.json`]: METER, [`${DIR}/respawn.json`]: MARK_CHAIN, [`${DIR}/respawn-main.json`]: CONFIRM(WRITTEN) }))
    .toBe(MARKED)
})

test('a chained marker and a confirm after its written: respawn marked', async (t: any, on: any) => {
  expect(await band(t, on, { [`${DIR}/meter.json`]: METER, [`${DIR}/respawn.json`]: MARK_CHAIN, [`${DIR}/respawn-main.json`]: CONFIRM(WRITTEN + 3) }))
    .toBe(MARKED)
})

test('a chained marker and a confirm before its written: respawn unconfirmed', async (t: any, on: any) => {
  expect(await band(t, on, { [`${DIR}/meter.json`]: METER, [`${DIR}/respawn.json`]: MARK_CHAIN, [`${DIR}/respawn-main.json`]: CONFIRM(WRITTEN - 60) }))
    .toBe(UNCONFIRMED)
})

test('a chained marker and a confirm that does not parse: respawn unconfirmed', async (t: any, on: any) => {
  expect(await band(t, on, { [`${DIR}/meter.json`]: METER, [`${DIR}/respawn.json`]: MARK_CHAIN, [`${DIR}/respawn-main.json`]: '{' }))
    .toBe(UNCONFIRMED)
})

test('a marker with no chain: respawn marked', async (t: any, on: any) => {
  expect(await band(t, on, { [`${DIR}/meter.json`]: METER, [`${DIR}/respawn.json`]: MARK_NO_CHAIN }))
    .toBe(MARKED)
})

// ---- Packet S34 ruling 6: a rate limit ended the last turn, so the band names /model ----
// The one fixture both twins read: tests/test_s34.py reads these lines and asserts mod.py's
// limit_note gives LIMIT_NOTE for LIMITED alone and over ENDED_BEFORE, and none over
// ENDED_AFTER or for OVERLOADED.
const LIMITED = '{"at": 1791806370.25, "error": "rate_limit"}'
const OVERLOADED = '{"at": 1791806370.25, "error": "overloaded"}'
const ENDED_BEFORE = '{"at": 1791806300}'
const ENDED_AFTER = '{"at": 1791806400.5}'
const LIMIT_NOTE = "limit: the model's limit ended the last turn; /model to switch"

test('limited.json after the last turn end: the limit note in place of the zone', async (t: any, on: any) => {
  expect(await band(t, on, { [`${DIR}/meter.json`]: METER, [`${DIR}/limited.json`]: LIMITED, [`${DIR}/turn-ended.json`]: ENDED_BEFORE }))
    .toBe(`session: ctx 62% · turns 31% · ${LIMIT_NOTE}`)
})

test('limited.json and no turn end yet: the note, and before the first meter too', async (t: any, on: any) => {
  expect(await band(t, on, { [`${DIR}/meter.json`]: METER, [`${DIR}/limited.json`]: LIMITED, [`${DIR}/respawn.json`]: '{}' }))
    .toBe(`session: ctx 62% · turns 31% · ${LIMIT_NOTE} · respawn marked`)
})

test('no meter yet, limited: the note in place of no meter', async (t: any, on: any) => {
  expect(await band(t, on, { [`${DIR}/limited.json`]: LIMITED })).toBe(`session: ${LIMIT_NOTE}`)
})

test('a later turn end clears the note; another error never shows it', async (t: any, on: any) => {
  expect(await band(t, on, { [`${DIR}/meter.json`]: METER, [`${DIR}/limited.json`]: LIMITED, [`${DIR}/turn-ended.json`]: ENDED_AFTER }))
    .toBe('session: ctx 62% · turns 31% · notice')
})

test('overloaded is not the model\'s limit: the zone stands', async (t: any, on: any) => {
  expect(await band(t, on, { [`${DIR}/meter.json`]: METER, [`${DIR}/limited.json`]: OVERLOADED }))
    .toBe('session: ctx 62% · turns 31% · notice')
})

// ---- Packet S41: the model and the window, the engine's beside it when they differ ----
// The one fixture both twins read: tests/test_mod.py reads these three lines and asserts
// mod.py's facts gives FACTS_LINE for FACTS_METER and FACTS_MEASURE.
const FACTS_METER = '{"pct_context": 64.2, "pct_turns": 6, "zone": "clear", "ts": "2026-10-12T11:56:33+00:00", "model": "claude-opus-5-5", "window": 200000, "window_source": "session:claude-opus-5-5"}'
const FACTS_MEASURE = '{"at": "2026-10-12T11:59:50+00:00", "context": {"tokens": 128000, "window": 1000000, "percent": 12.8}, "rateLimits": [], "cost": null, "changed": ["context"]}'
const FACTS_LINE = 'opus 5.5 · 200K (engine 1M)'
// pl1 R2: no word for the `clear` zone.
const REST = 'ctx 64% · turns 6% · 207s old'
const meterWith = (o: Record<string, unknown>): string => JSON.stringify({ ...JSON.parse(FACTS_METER), ...o })
const measureWith = (w: unknown): string => JSON.stringify({ ...JSON.parse(FACTS_MEASURE), context: { tokens: 1, window: w } })
const s41 = (t: any, on: any, m: string | null, x: string | null = null, columns = 120) =>
  band(t, on, { ...(m === null ? {} : { [`${DIR}/meter.json`]: m }), ...(x === null ? {} : { [`${DIR}/measure.json`]: x }) }, columns)

test('s41: the line names the model and the resolved window', async (t: any, on: any) => {
  expect(await s41(t, on, FACTS_METER)).toBe(`session: opus 5.5 · 200K · ${REST}`)
})

test('s41: the engine measuring another window: both, the engine in brackets', async (t: any, on: any) => {
  expect(await s41(t, on, FACTS_METER, FACTS_MEASURE)).toBe(`session: ${FACTS_LINE} · ${REST}`)
})

test('s41: the engine measuring the same window: the window once', async (t: any, on: any) => {
  expect(await s41(t, on, FACTS_METER, measureWith(200000))).toBe(`session: opus 5.5 · 200K · ${REST}`)
})

test('s41: fable on 1M, shortened', async (t: any, on: any) => {
  expect(await s41(t, on, meterWith({ model: 'claude-fable-5-1', window: 1000000 }), measureWith(1000000)))
    .toBe(`session: fable 5.1 · 1M · ${REST}`)
})

test('s41: sonnet, and a window of another size as Nk', async (t: any, on: any) => {
  expect(await s41(t, on, meterWith({ model: 'claude-sonnet-5-5', window: 128000 })))
    .toBe(`session: sonnet 5.5 · 128K · ${REST}`)
})

test('s41: an unknown id is shown as given', async (t: any, on: any) => {
  expect(await s41(t, on, meterWith({ model: 'local-model' }))).toBe(`session: local-model · 200K · ${REST}`)
})

test('s41: an unknown long id is clipped to 24 characters', async (t: any, on: any) => {
  expect(await s41(t, on, meterWith({ model: 'a-local-model-with-a-long-name-v2' })))
    .toBe(`session: a-local-model-with-a-lo… · 200K · ${REST}`)
})

test('s41: no model: the window alone', async (t: any, on: any) => {
  expect(await s41(t, on, meterWith({ model: null }), FACTS_MEASURE)).toBe(`session: 200K (engine 1M) · ${REST}`)
})

test('s41: no resolved window: the engine\'s alone', async (t: any, on: any) => {
  expect(await s41(t, on, meterWith({ window: null }), FACTS_MEASURE)).toBe(`session: opus 5.5 · engine 1M · ${REST}`)
})

test('s41: a wrong-typed model and window, an unparseable measure: no part, the rest unchanged', async (t: any, on: any) => {
  expect(await s41(t, on, meterWith({ model: 7, window: '200000' }), '{not json')).toBe(`session: ${REST}`)
})

test('s41: an empty model, a zero window, a measure with no context: no part', async (t: any, on: any) => {
  expect(await s41(t, on, meterWith({ model: '', window: 0 }), JSON.stringify({ context: null }))).toBe(`session: ${REST}`)
})

test('s41: a list for a model, a negative window, a string engine window: no part', async (t: any, on: any) => {
  expect(await s41(t, on, meterWith({ model: ['x'], window: -1 }), measureWith('1000000'))).toBe(`session: ${REST}`)
})

test('s41: a measure and no meter: no meter, as before', async (t: any, on: any) => {
  expect(await s41(t, on, null, FACTS_MEASURE)).toBe(NO_METER)
})

test('s41: the line with both windows still fits bodyColumns', async (t: any, on: any) => {
  const line = await s41(t, on, FACTS_METER, FACTS_MEASURE, 30)
  expect(line.length).toBeLessThanOrEqual(30)
  expect(line).toStartWith('session: opus 5.5 · 200K')
})

// ---- Packet S41 Amendment 1: the cases both twins read ----
// tests/test_mod.py reads these two lines and asserts mod.py's model_name and window_label
// give each; here the line shows each. A dated id with no minor, full-width digits and 13
// astral characters are shown as given; 25 are clipped to 23 and the ellipsis.
const NAME_CASES = '[["claude-opus-5-5", "opus 5.5"], ["claude-opus-4-1-20250805", "opus 4.1"], ["claude-opus-4-20250514", "claude-opus-4-20250514"], ["claude-sonnet-4-20250514", "claude-sonnet-4-20250514"], ["claude-opus-５-５", "claude-opus-５-５"], ["claude-opus-5-5[1m]", "claude-opus-5-5[1m]"], ["𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚", "𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚"], ["𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚", "𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚𝐚…"]]'
const WINDOW_CASES = '[[1000000, "1M"], [200000, "200K"], [200500, "200K"], [1000, "1K"], [999.9, "999"], [500, "500"], [1, "1"], [0.5, null], [0, null], [1e400, null]]'

// ---- Packet sd1-opus-default D4: the context ceiling beside the percent ----
// tests/test_mod.py reads this line and asserts mod.py's window_label gives each label; here
// the band shows it in brackets after ctx, and no bracket where the label is null.
const CEILING_CASES = '[[400000, "400K"], [180000, "180K"], [1000000, "1M"], [null, null], ["400000", null], [true, null], [0, null], [-1, null]]'

for (const [c, label] of JSON.parse(CEILING_CASES) as [unknown, string | null][]) {
  test(`sd1: a ceiling of ${JSON.stringify(c)} reads ${label === null ? 'no bracket' : label}`, async (t: any, on: any) => {
    const m = meterWith({ pct_context: 14, ceilings: { context: c, turns: 400 } })
    expect(await s41(t, on, m)).toBe(`session: opus 5.5 · 200K · ctx 14%${label === null ? '' : ` (${label})`} · turns 6% · 207s old`)
  })
}

test('sd1: the owner\'s line', async (t: any, on: any) => {
  const m = meterWith({ pct_context: 14, window: 1000000, ceilings: { context: 400000, turns: 400 } })
  expect(await s41(t, on, m)).toBe(`session: opus 5.5 · 1M · ctx 14% (400K) · turns 6% · 207s old`)
})

test('sd1: no ceilings key: the line as before', async (t: any, on: any) => {
  expect(await s41(t, on, meterWith({ pct_context: 14 }))).toBe(`session: opus 5.5 · 200K · ctx 14% · turns 6% · 207s old`)
})

test('sd1: ceilings: null: the line as before', async (t: any, on: any) => {
  expect(await s41(t, on, meterWith({ pct_context: 14, ceilings: null }))).toBe(`session: opus 5.5 · 200K · ctx 14% · turns 6% · 207s old`)
})

for (const [id, name] of JSON.parse(NAME_CASES) as [string, string][]) {
  test(`s41 a1: the model ${JSON.stringify(id)} reads ${JSON.stringify(name)}`, async (t: any, on: any) => {
    expect(await s41(t, on, meterWith({ model: id }))).toBe(`session: ${name} · 200K · ${REST}`)
  })
}

for (const [w, label] of JSON.parse(WINDOW_CASES) as [number, string | null][]) {
  test(`s41 a1: a window of ${w} reads ${label}`, async (t: any, on: any) => {
    expect(await s41(t, on, meterWith({ window: w })))
      .toBe(`session: opus 5.5 · ${label === null ? '' : `${label} · `}${REST}`)
  })
}

test('s41 a1: an integer past a double, in the meter and the measure: no window part', async (t: any, on: any) => {
  const huge = '1' + '0'.repeat(400)
  const m = FACTS_METER.replace('"window": 200000', `"window": ${huge}`)
  const x = FACTS_MEASURE.replace('"window": 1000000', `"window": ${huge}`)
  expect(m).not.toBe(FACTS_METER)
  expect(x).not.toBe(FACTS_MEASURE)
  expect(await s41(t, on, m, x)).toBe(`session: opus 5.5 · ${REST}`)
})

// ---- Packet S27b: admission's line under the session's, from band.json ----
const lines = async (t: any, on: any, files: Record<string, string>, columns = 120,
                     hasSurvey = false, below: any = undefined) => {
  if (below !== undefined) on('ui.render', () => below)
  await band(t, on, files, columns)
  return t.ui.render(PROPS(columns, hasSurvey))
}
const texts = (tree: any): any[] => (tree.children as any[]).map(c => c.type === 'Text' ? textOf(c) : c)
// Packet al15c-band-words B1: the owner's band draws `sub N`, this session's, where the model's
// line (these fixtures, which Python's prompt line draws) has the login's `helpers n/m`; with no
// `subs` in band.json, N is 0.
const sub0 = (line: string): string => line.replace(/helpers \d+\/\d+|\d+ helpers?(?= ·|$)/, 'sub 0')

test('the band draws band.json as a second line, the text Python draws from the same file', async (t: any, on: any) => {
  const tree: any = await lines(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: BAND })
  expect(texts(tree)).toEqual(['session: ctx 62% · turns 31% · notice', sub0(BAND_LINE)])
})

test('the seven-day reset bounding the horizon: week resets, as Python draws it', async (t: any, on: any) => {
  const tree: any = await lines(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: BAND_WEEK })
  expect(texts(tree)).toEqual(['session: ctx 62% · turns 31% · notice', sub0(BAND_WEEK_LINE)])
})

test('the second line is cut to bodyColumns: 40', async (t: any, on: any) => {   // pl2: 70 wide, so 40
  const tree: any = await lines(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: BAND }, 40)
  expect(texts(tree)[1]).toBe('5h 72% → 91% · resets 13:12 (1h12) · su…')
})

test('s35: two accounts: the band draws this session\'s own account, the line Python draws', async (t: any, on: any) => {
  const tree: any = await lines(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: BAND_TWO })
  expect(texts(tree)).toEqual(['session: ctx 62% · turns 31% · notice', sub0(BAND_TWO_LINE)])
})

test('s35: a session with no account, and a band.json from before S35, draw the top level', async (t: any, on: any) => {
  const other = JSON.parse(BAND_TWO)
  other.sessions = { 'sess-2': '2026-10-21T22:00Z' }
  expect(texts(await lines(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: JSON.stringify(other) }))[1]).toBe(sub0(BAND_LINE))
})

test('no band.json, or an unreadable one: the session line alone', async (t: any, on: any) => {
  expect(texts(await lines(t, on, { [`${DIR}/meter.json`]: METER })))
    .toEqual(['session: ctx 62% · turns 31% · notice'])
})

test('band.json unparseable: the session line alone', async (t: any, on: any) => {
  expect(texts(await lines(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: '{not json' })))
    .toEqual(['session: ctx 62% · turns 31% · notice'])
})

test('no reading: 5h no reading', async (t: any, on: any) => {
  const tree: any = await lines(t, on, { [`${DIR}/meter.json`]: METER,
    [BAND_JSON]: JSON.stringify({ mode: 'observe', at: '2026-10-12T11:57:00+00:00' }) })
  expect(texts(tree)[1]).toBe('5h no reading · sub 0 · 180s old')   // pl1 R1: no mode's word
})

test('s51: a five-hour login with only its week: 5h no reading, then the week, the text Python draws', async (t: any, on: any) => {
  const tree: any = await lines(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: BAND_WEEK_ONLY })
  expect(texts(tree)[1]).toBe(sub0(BAND_WEEK_ONLY_LINE))
})

test('s43: a login with no five-hour window: its own line, the text Python draws', async (t: any, on: any) => {
  const tree: any = await lines(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: BAND_NONE })
  expect(texts(tree)).toEqual(['session: ctx 62% · turns 31% · notice', sub0(BAND_NONE_LINE)])
})

test('s43: a none entry with no week reading: the parts with a figure', async (t: any, on: any) => {
  const tree: any = await lines(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: BAND_NONE_BARE })
  expect(texts(tree)[1]).toBe(sub0(BAND_NONE_BARE_LINE))
})

test('s43: a none account draws its line beside a five-hour top level', async (t: any, on: any) => {
  const two = JSON.parse(BAND)
  two.accounts = { k: JSON.parse(BAND_NONE) }
  two.sessions = { 'sess-1': 'k' }
  const tree: any = await lines(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: JSON.stringify(two) })
  expect(texts(tree)[1]).toBe(sub0(BAND_NONE_LINE))
})

for (const [entry, line] of JSON.parse(BAND_NONE_CASES)) {
  test(`s43: a none entry's corner, the case Python reads: ${JSON.stringify(entry)}`, async (t: any, on: any) => {
    const tree: any = await lines(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: JSON.stringify(entry) })
    expect(texts(tree)[1]).toBe(admissionLine(JSON.stringify(entry), NOW, 'sess-1', [], 0))
    expect(admissionLine(JSON.stringify(entry), NOW)).toBe(line)
  })
}

// ---- Packet S53, NICE n15: the mix's part, the twin of Python's _mix_part ----
for (const [entry, line] of JSON.parse(MIX_CASES) as [any, string][]) {
  test(`s53 n15: the mix's part, the line Python draws: ${JSON.stringify(entry.mix)}`, () => {
    expect(admissionLine(JSON.stringify(entry), NOW)).toBe(line)
  })
}

test('s53 n15: the band draws the mix part under the session line', async (t: any, on: any) => {
  const [entry, line] = JSON.parse(MIX_CASES)[0]
  const tree: any = await lines(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: JSON.stringify(entry) })
  expect(texts(tree)).toEqual(['session: ctx 62% · turns 31% · notice', '5h no reading · sub 0 · 7d 40%'])
  expect(line).toBe('5h no reading · 7d 40%')   // pl1 R1: the shares and `next` are status's; pl2 R2: no `resets 0`
})

test('s53 n15: a mix that throws when read draws nothing, and the line stands', () => {
  const trap = new Proxy({}, { get: () => { throw new Error('trap') }, has: () => { throw new Error('trap') },
    getOwnPropertyDescriptor: () => { throw new Error('trap') } })
  expect(mixPart(trap, NOW)).toEqual([])
  expect(mixPart(undefined, NOW)).toEqual([])
  expect(admissionLine('{"P7": 26, "mix": {"points": {"fable": 1}, "budgets": {"fable": 50}, "until": 7}}', NOW))
    .toBe('5h no reading · 7d 26%')
})

// ---- Packet pl2: the line's dynamic parts, the twin of Python's band_line (R4) ----
for (const [entry, now, line] of JSON.parse(PL2_CASES) as [any, string, string][]) {
  test(`pl2: the line Python draws at ${now}: ${line}`, () => {
    expect(admissionLine(JSON.stringify(entry), Date.parse(now))).toBe(line)
  })
}

// ---- Packet pl1: the line tidied (R1), and no word for the `clear` zone (R2) ----
test("pl1 R1: the owner's state draws the owner's tidied line", async (t: any, on: any) => {
  expect(admissionLine(PL1_OWNER, NOW)).toBe(PL1_OWNER_LINE)
  const tree: any = await lines(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: PL1_OWNER })
  expect(texts(tree)).toEqual(['session: ctx 62% · turns 31% · notice', sub0(PL1_OWNER_LINE)])
})

test('pl1 R1: the mix off draws the line the mix on draws, less its resets count', () => {
  const on5 = JSON.parse(PL1_OWNER)
  const off = { ...on5 }
  delete off.mix
  expect(admissionLine(JSON.stringify(off), NOW)).toBe(PL1_OWNER_LINE.replace(' · resets 1', ''))
  on5.mix.resets_left = null
  expect(admissionLine(JSON.stringify(on5), NOW)).toBe(admissionLine(JSON.stringify(off), NOW))
})

for (const [zone, said] of [['clear', ''], ['notice', ' · notice'], ['wind-down', ' · wind-down'],
                            ['reserve', ' · reserve'], ['exhausted', ' · exhausted'], ['unknown', ' · unknown']]) {
  test(`pl1 R2: the session line in the ${zone} zone`, async (t: any, on: any) => {
    const m = JSON.stringify({ ...JSON.parse(METER), zone })
    expect(await band(t, on, { [`${DIR}/meter.json`]: m })).toBe(`session: ctx 62% · turns 31%${said}`)
  })
}

for (const [band5, line] of [[BAND, BAND_LINE], [BAND_WEEK, BAND_WEEK_LINE], [BAND_TWO, BAND_TWO_LINE]]) {
  for (const window of ['five_hour', 'auto', 'NONE', null, 7, ['none']]) {
    test(`s43: window ${JSON.stringify(window)} draws the five-hour line, byte for byte: ${line}`, async (t: any, on: any) => {
      const o = JSON.parse(band5)
      o.window = window
      for (const a of Object.values(o.accounts ?? {})) (a as any).window = window
      const tree: any = await lines(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: JSON.stringify(o) })
      expect(texts(tree)[1]).toBe(sub0(line))
    })
  }
}

test('while hasSurvey: neither line, and what next gives', async (t: any, on: any) => {
  const survey = { type: 'Text', props: {}, children: ['survey: how was it?'] }
  const tree: any = await lines(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: BAND }, 120, true, survey)
  expect(tree).toMatchObject(survey) // the engine (2.1.299) tags a node with its plugin: `part`
})

test('another mod\'s line is kept under the two', async (t: any, on: any) => {
  const other = { type: 'Text', props: {}, children: ['other: its own line'] }
  const tree: any = await lines(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: BAND }, 120, false, other)
  // The lines as drawn, top to bottom: from the 2.1.323 client the engine stacks the test's
  // tree beside the band's own column (a column in a column), not through the band's `next`.
  const flat = (n: any): any[] => n?.type === 'Text' ? [textOf(n)]
    : Array.isArray(n?.children) ? (n.children as any[]).flatMap(flat) : [n]
  expect(flat(tree)).toEqual(['session: ctx 62% · turns 31% · notice', sub0(BAND_LINE), 'other: its own line'])
})

// Fix round 1: the classic SessionStart hook makes the session dir after the module's
// session.start has run, so `mod start` is retried on every 5 s tick until it answers.
const retrying = async (t: any, on: any, failures: number, refuse: { sleep?: any, invalidate?: any } = {}) => {
  mock.env(on, { AGENTIK_LEGACY_ABOVE_PROMPT: '1' })
  const argvs: string[] = []
  const logged: unknown[] = []
  const sleepers: Array<(v: unknown) => void> = []
  on('session.start', ($: any, e: any) => e)
  on('session.id', () => ({ value: 'sess-1' }))
  on('process.run', ($: any, e: any) => {
    // The module records admission's lines too (packet S25): only `mod start` is counted.
    if (e.argv?.[1] === 'admission') return { value: { exitCode: 0, stdout: '', stderr: '' } }
    argvs.push(JSON.stringify(e.argv))
    return { value: argvs.length <= failures
      ? { code: 1, stdout: '', stderr: 'agentik-session: no session sess-1' }
      : { code: 0, stdout: JSON.stringify({ dir: DIR }), stderr: '' } }
  })
  on('fs.read', ($: any, e: any) => {
    if (e.path !== `${DIR}/meter.json`) throw new Error(`ENOENT ${e.path}`)
    return { value: METER }
  })
  on('clock.now', () => ({ value: NOW }))
  // Only the band's 5 s tick is driven; admission's 1 s bounds (fix round 1, F2) never pass.
  on('clock.sleep', refuse.sleep ?? (($: any, e: any) => Number(e.ms) === 5000
    ? new Promise(resolve => { sleepers.push(resolve) }) : new Promise(() => {})))
  on('ui.invalidate', refuse.invalidate ?? (() => ({ value: undefined })))
  on('ui.log', ($: any, e: any) => { logged.push(e); return { value: undefined } })
  const answered = await t.session.start({ cwd: '/repo' })
  // A tick ends when the loop is parked on its next 5 s sleep (S41 Amendment 1): a fixed
  // 20 ms let a loaded machine end the test first, and the counts below went with it. The
  // loop's late clock.sleep, with the test's handlers gone, now ends that loop (S50).
  const tick = async () => {
    sleepers.shift()?.({ value: undefined })
    for (let i = 0; i < 400 && sleepers.length === 0; i++) await new Promise(resolve => setTimeout(resolve, 5))
  }
  const draw = async () => textOf(((await t.ui.render(PROPS(120))) as any).children[0])
  return { argvs, logged, answered, sleepers, tick, draw }
}

test('mod start failing twice: the third try, on the second tick, draws the meter', async (t: any, on: any) => {
  const { argvs, tick, draw } = await retrying(t, on, 2)
  expect(await draw()).toBe(NO_METER)
  await tick()
  expect(await draw()).toBe(NO_METER)
  await tick()
  expect(await draw()).toBe('session: ctx 62% · turns 31% · notice')
  expect(argvs).toEqual([JSON.stringify(ARGV), JSON.stringify(ARGV), JSON.stringify(ARGV)])
  await tick()
  expect(argvs.length).toBe(3)
})

test('mod start never answering: 24 tries, then the doctor line', async (t: any, on: any) => {
  const { argvs, tick, draw } = await retrying(t, on, 1000)
  for (let i = 0; i < 30; i++) await tick()
  expect(argvs.length).toBe(24)
  expect(await draw()).toBe(NO_METER)
})

// Packet S50: a refused clock ends the band's loop, silently; a refused redraw does not (the
// catch itself is tested under Amendment 1's fake `$`, below).
test('clock.sleep refusing the loop: no stray rejection, no further call, session.start answered', async (t: any, on: any) => {
  let refused = 0
  // A loop that went on past a refusal would spin: the fourth call parks this test's loop, so
  // the count below fails. Such a `catch { continue }` is red either way: the refuter's run hit
  // the wall instead (rc 124), since earlier tests' loops spin once their handlers are gone.
  const sleep = ($: any, e: any) => {
    if (Number(e.ms) !== 5000 || refused >= 3) return new Promise(() => {})
    refused += 1
    return { deny: 'the clock refuses' }
  }
  const { argvs, logged, answered, draw } = await retrying(t, on, 0, { sleep })
  // A stray rejection fails the file, not this test: the runner's own `the file ran to its end`
  // names the deny's text (this sandbox has no `process` to listen on). These two turns of the
  // event loop let the loop's refusal land; no timer's length is what the test waits on.
  for (let i = 0; i < 2; i++) await new Promise(resolve => setTimeout(resolve, 0))
  expect(refused).toBe(1)
  expect(answered).toEqual({ cwd: '/repo' })
  expect(argvs).toEqual([JSON.stringify(ARGV)])
  expect(logged).toEqual([])
  expect(await draw()).toBe('session: ctx 62% · turns 31% · notice')
})

test('a redraw denied on a tick, the engine dropping it: the next tick still runs and draws the meter', async (t: any, on: any) => {
  let redraws = 0
  // The first is session.start's own redraw, outside the loop; the second is the first tick's.
  // This engine drops a refused redraw (`$.ui.invalidate dropped`) and answers the module, so
  // the module never sees a refusal here: this test holds the engine's outcome, on either loop,
  // and does not reach the loop's catch. Every answer tried: a throw, a rejection, `{ deny }`,
  // a bad result.
  const invalidate = () => {
    redraws += 1
    return redraws === 2 ? { deny: 'the redraw refuses' } : { value: undefined }
  }
  const { argvs, logged, tick, draw } = await retrying(t, on, 2, { invalidate })
  expect(await draw()).toBe(NO_METER)
  await tick()
  expect(redraws).toBe(2)
  expect(await draw()).toBe(NO_METER)
  await tick()
  expect(redraws).toBe(3)
  expect(argvs.length).toBe(3)
  expect(logged).toEqual([])
  expect(await draw()).toBe('session: ctx 62% · turns 31% · notice')
})

// Packet S50 Amendment 1 (the refuter's F1): the engine above never lets `$.ui.invalidate`
// refuse the module, so ruling 2's catch is reached by calling `register` with a fake `$`.
// Every fake answers in microtasks, so one turn of the event loop settles a tick.
const faked = (invalidate: (n: number) => Promise<void>, plugin: any = { root: ROOT }) => {
  const handlers: Record<string, any> = {}
  // The module chains `.catch` on what `on` gives for its admission hooks.
  const on: any = (name: string, a: any, b: any) => { handlers[name] = b ?? a; return { catch: () => {} } }
  register(on)
  const sleepers: Array<() => void> = []
  const seen = { sleeps: 0, redraws: 0, starts: 0 }
  const ran: string[][] = []
  const $: any = {
    env: { get: async (k: string) => k === 'AGENTIK_LEGACY_ABOVE_PROMPT' ? '1' : undefined },
    session: { id: async () => 'sess-1' },
    clock: {
      now: async () => NOW,
      // Only the band's 5 s tick is driven, as in `retrying`.
      sleep: (ms: number) => {
        if (ms !== 5000) return new Promise(() => {})
        seen.sleeps += 1
        return new Promise<void>(resolve => { sleepers.push(resolve) })
      },
    },
    ui: { invalidate: () => { seen.redraws += 1; return invalidate(seen.redraws) } },
    plugin,
    process: { run: async (argv: string[]) => {
      ran.push(argv)
      if (argv[1] !== 'mod') return { exitCode: 0, stdout: '', stderr: '' }
      seen.starts += 1
      return seen.starts <= 2
        ? { exitCode: 1, stdout: '', stderr: 'agentik-session: no session sess-1' }
        : { exitCode: 0, stdout: JSON.stringify({ dir: DIR }), stderr: '' }
    } },
    fs: { read: async (path: string) => {
      if (path !== `${DIR}/meter.json`) throw new Error(`ENOENT ${path}`)
      return METER
    } },
  }
  const start = () => handlers['session.start']($, { cwd: '/repo' }, async (e: any) => e)
  const tick = async () => {
    sleepers.shift()?.()
    await new Promise(resolve => setTimeout(resolve, 0))
  }
  const draw = async () => textOf((await handlers['ui.render']($, PROPS(120), async () => null)).children[0])
  return { seen, ran, start, tick, draw }
}

// sc2 Amendment 1: `undefined/bin/...` is a relative path, and could run a file in the cwd.
const NO_ROOTS: Array<[string, any]> = [['absent', {}], ['null', { root: null }], ['empty', { root: '' }], ['relative', { root: 'plugins/session' }], ['a number', { root: 7 }]]
for (const [how, plugin] of NO_ROOTS) test(`a plugin root that is ${how}: no process ran, and the band says no meter`, async () => {
  const { seen, ran, start, tick, draw } = faked(() => Promise.resolve(), plugin)
  await start()
  await tick()
  expect(ran).toEqual([])
  expect(seen.starts).toBe(0)
  expect(await draw()).toBe(NO_METER)
})

const REFUSALS: Array<[string, () => Promise<void>]> = [
  ['rejecting', () => Promise.reject(new Error('the redraw refuses'))],
  ['throwing', () => { throw new Error('the redraw refuses') }],
]
for (const [how, refuse] of REFUSALS) test(`ui.invalidate ${how} on a tick: a later tick still runs and draws the meter`, async () => {
  // The first redraw is session.start's own, outside the loop; the second is the first tick's.
  const { seen, start, tick, draw } = faked(n => n === 2 ? refuse() : Promise.resolve())
  await start()
  await tick()
  expect(seen).toEqual({ sleeps: 2, redraws: 2, starts: 2 })
  expect(await draw()).toBe(NO_METER)
  await tick()
  expect(seen).toEqual({ sleeps: 3, redraws: 3, starts: 3 })
  expect(await draw()).toBe('session: ctx 62% · turns 31% · notice')
})

// Packet M2: every session.measure sends one `measure record` (the four figures, never a
// message's text), and admission's reading beside it when a window moved; either call
// rejecting or hanging still reaches `next`, and the hook answers what `next` settled to.
const MEASURED = [BIN, 'measure', 'record', '--session', 'sess-1']
const READING = [BIN, 'admission', 'record', '--session', 'sess-1']
const LIMITS = [{ kind: 'five_hour', percentUsed: 41.5, resetsAt: '2026-10-12T14:05:00Z' }]
const MEASURE_IN = { context: { tokens: 20000, window: 200000, percent: 10 }, rateLimits: LIMITS,
  cost: { usd: 1.25 }, prompt: 'never sent', message: 'secret text' }

const measuring = (on: any, fail: Record<string, 'reject' | 'hang'> = {}) => {
  const calls: Array<{ argv: string[], stdin: any, raw: any }> = []
  const seen: any[] = []
  const hangs = Object.values(fail).includes('hang')
  on('session.id', () => ({ value: 'sess-1' }))
  on('ui.log', () => ({ value: undefined }))
  // A bound passes after 30 ms only when a call hangs; otherwise no wait ever ends.
  on('clock.sleep', () => hangs
    ? new Promise(resolve => setTimeout(() => resolve({ value: undefined }), 30)) : new Promise(() => {}))
  on('process.run', ($: any, e: any) => {
    const init = e.init ?? e
    calls.push({ argv: e.argv, stdin: JSON.parse(String(init.stdin ?? 'null')), raw: e })
    const how = fail[String(e.argv?.[1])]
    if (how === 'reject') throw new Error('ENOENT: agentik-session not found')
    if (how === 'hang') return new Promise(() => {})
    return { value: { exitCode: 0, stdout: '', stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  on('session.measure', ($: any, e: any) => { seen.push(e); return { changed: e.changed } })
  return { calls, seen }
}

const argvs = (calls: Array<{ argv: string[] }>) => calls.map(c => JSON.stringify(c.argv)).sort()

// Packet S45, the record's A13 (a control): the window the engine reports is the figure sent.
for (const w of [200000, 1000000]) {
  test(`s45 a13: an event at window ${w} sends that figure on measure record's stdin`, async (t: any, on: any) => {
    const { calls } = measuring(on)
    await t.session.measure({ ...MEASURE_IN, context: { tokens: 20000, window: w, percent: 2 }, changed: ['context'] })
    expect(calls[0].argv).toEqual(MEASURED)
    expect(calls[0].stdin.context.window).toBe(w)
  })
}

test('a measure without rateLimits changed sends one measure record and no reading', async (t: any, on: any) => {
  const { calls, seen } = measuring(on)
  const r: any = await t.session.measure({ ...MEASURE_IN, changed: ['context'] })
  expect(seen.length).toBe(1)
  expect(r.changed).toEqual(['context'])
  expect(argvs(calls)).toEqual([JSON.stringify(MEASURED)])
  expect(calls[0].stdin).toEqual({ context: { tokens: 20000, window: 200000, percent: 10 },
    rateLimits: LIMITS, cost: { usd: 1.25 }, changed: ['context'] })
  expect(JSON.stringify(calls[0].raw)).not.toContain('never sent')
  expect(JSON.stringify(calls[0].raw)).not.toContain('secret text')
})

test('a measure with rateLimits changed sends the measure record and admission\'s reading', async (t: any, on: any) => {
  const { calls, seen } = measuring(on)
  await t.session.measure({ ...MEASURE_IN, changed: ['rateLimits', 'context'] })
  expect(seen.length).toBe(1)
  expect(argvs(calls)).toEqual([JSON.stringify(READING), JSON.stringify(MEASURED)].sort())
  const m = calls.find(c => c.argv[1] === 'measure')!
  expect(Object.keys(m.stdin).sort()).toEqual(['changed', 'context', 'cost', 'rateLimits'])
  for (const c of calls) {
    expect(JSON.stringify(c.raw)).not.toContain('never sent')
    expect(JSON.stringify(c.raw)).not.toContain('secret text')
  }
})

for (const verb of ['measure', 'admission'] as const) {
  for (const how of ['reject', 'hang'] as const) {
    test(`the ${verb} call ${how === 'reject' ? 'rejecting' : 'hanging'}: next is reached and the other call is sent`, async (t: any, on: any) => {
      const { calls, seen } = measuring(on, { [verb]: how })
      const r: any = await t.session.measure({ ...MEASURE_IN, changed: ['rateLimits'] })
      expect(seen.length).toBe(1)
      expect(r.changed).toEqual(['rateLimits'])
      expect(argvs(calls)).toEqual([JSON.stringify(READING), JSON.stringify(MEASURED)].sort())
    })
  }
}

// sc2, the mod's root: every call the mod makes is under its root, whatever PATH holds.
test('the mod calls the tool under its root, never by name from PATH', async (t: any, on: any) => {
  const seen: string[] = []
  on('session.start', ($: any, e: any) => e)
  on('session.id', () => ({ value: 'sess-1' }))
  on('process.run', ($: any, e: any) => {
    seen.push(String(e.argv[0]))
    return { value: { exitCode: 0, stdout: JSON.stringify({ dir: DIR }), stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  on('fs.read', ($: any, e: any) => { throw new Error(`ENOENT ${e.path}`) })
  on('clock.now', () => ({ value: NOW }))
  on('clock.sleep', () => new Promise(() => {}))
  on('ui.invalidate', () => ({ value: undefined }))
  await t.session.start({ cwd: '/repo' })
  await t.ui.render(PROPS(120))
  expect(seen.length).toBeGreaterThan(0)
  expect(seen.filter(p => p !== BIN)).toEqual([])
})

// ---- Packet al5-band: the API lane's running agents of this session, on the owner's band ----
// [entry, records, line] each at NOW, a record an object (its JSON text) or a string (the text as
// it stands); API_NONE, record sets that count nothing, each drawing the pin's line. tests/test_band.py
// reads these lines and asserts Python's band_line draws the same. A string record's quotes are
// escaped as this literal needs (`\\"`); the test reads the literal as JavaScript does. Fix 1 R2:
// the last six API_NONE rows are what the Mod refuses and Python once took (beats of fullwidth
// and Arabic-Indic digits, NaN, Infinity, -Infinity).
const API_REC = '{"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}, {"run": "r2", "type": "explore"}, {"run": "r3", "type": "explore"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}'
const API_CASES = '[[{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [{"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}, {"run": "r2", "type": "explore"}, {"run": "r3", "type": "explore"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}], "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api 3 · 1 deferred · 7d 41%"], [{"window": "none", "running": 3}, [{"schema": "agentik.api.live/1", "fanout": "f2", "running": [{"run": "r4", "type": "review"}], "queued": 1, "beat": "2026-10-12T11:59:30Z", "ended": null}], "no 5h window · 3 helpers · api 1"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [{"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}, {"run": "r2", "type": "explore"}, {"run": "r3", "type": "explore"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}, {"schema": "agentik.api.live/1", "fanout": "f2", "running": [{"run": "r4", "type": "review"}], "queued": 1, "beat": "2026-10-12T11:59:30Z", "ended": null}], "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api 4 · 1 deferred · 7d 41%"], [{"window": "none", "slot": "Fri-1300Z", "P": null, "peak": null, "room": null, "P7": 62, "ceiling_7d": 97, "resetsAt": "2026-10-16T13:00:00+00:00", "until": "2026-10-16T13:00:00+00:00", "bound": "seven_day", "running": 3, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [{"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}, {"run": "r2", "type": "explore"}, {"run": "r3", "type": "explore"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}], "no 5h window · 7d 62% · week resets Fri 13:00 (4d1h) · 3 helpers · api 3"], [{"window": "five_hour", "slot": "Mon-1500Z", "P": null, "peak": null, "room": null, "P7": 3, "ceiling_7d": 97, "resetsAt": "2026-10-19T15:00:00+00:00", "until": "2026-10-19T15:00:00+00:00", "bound": "seven_day", "running": 0, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [{"schema": "agentik.api.live/1", "fanout": "f2", "running": [{"run": "r4", "type": "review"}], "queued": 1, "beat": "2026-10-12T11:59:30Z", "ended": null}], "5h no reading · 7d 3% · week resets Mon 15:00 (7d3h) · 0 helpers · api 1"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [{"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}, {"run": "r2", "type": "explore"}, {"run": "r3", "type": "explore"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}], "5h 72% → 91% · resets 13:12 (1h12) · api 3 · 1 deferred · 7d 41%"], [{"window": "none"}, [{"schema": "agentik.api.live/1", "fanout": "f2", "running": [{"run": "r4", "type": "review"}], "queued": 1, "beat": "2026-10-12T11:59:30Z", "ended": null}], "no 5h window · api 1"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [{"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}, {"run": "r2", "type": "explore"}, {"run": "r3", "type": "explore"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}, {"schema": "agentik.api.live/1", "fanout": "f3", "running": [{"run": "x", "type": "review"}], "queued": 1, "beat": "2026-10-12T11:59:29Z", "ended": null}, "{not json", {"schema": "agentik.api.live/2", "fanout": "f4", "running": [{"run": "y", "type": "review"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}], "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api 3 · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [{"schema": "agentik.api.live/1", "fanout": "f5", "running": [{"run": "a", "type": "plan"}], "queued": 1, "beat": "2026-10-12T11:59:59.5Z", "ended": null}], "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api 1 · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [{"schema": "agentik.api.live/1", "fanout": "f6", "running": [{"run": "a"}, {"run": "b", "type": ""}, {"run": "c", "type": 7}, "d", {"run": "e", "type": "review"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}], "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api 1 · 1 deferred · 7d 41%"], [{"window": "none", "running": 1, "at": "2026-10-12T11:57:00+00:00"}, [{"schema": "agentik.api.live/1", "fanout": "f2", "running": [{"run": "r4", "type": "review"}], "queued": 1, "beat": "2026-10-12T11:59:30Z", "ended": null}], "no 5h window · 1 helper · api 1 · 180s old"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [{"schema": "agentik.api.live/1", "fanout": "f7", "running": [{"run": "a", "type": "review"}, {"run": "b", "type": "build"}, {"run": "c", "type": "explore"}, {"run": "d", "type": "explore"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}], "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api 4 · 1 deferred · 7d 41%"]]'
const API_NONE = '[[], [{"schema": "agentik.api.live/1", "fanout": "f2", "running": [{"run": "r4", "type": "review"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": "2026-10-12T11:59:00Z"}], [{"schema": "agentik.api.live/1", "fanout": "f2", "running": [{"run": "r4", "type": "review"}], "queued": 1, "beat": "2026-10-12T11:59:29Z", "ended": null}], [{"schema": "agentik.api.live/2", "fanout": "f2", "running": [{"run": "r4", "type": "review"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}], [{"fanout": "f2", "running": [{"run": "r4", "type": "review"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}], ["{not json"], ["[1, 2]"], [{"schema": "agentik.api.live/1", "fanout": "f2", "running": [{"run": "r4", "type": "review"}], "queued": 1, "beat": "2026-10-12T11:59:50Z"}], [{"schema": "agentik.api.live/1", "fanout": "f2", "running": [{"run": "r4", "type": "review"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": false}], [{"schema": "agentik.api.live/1", "fanout": "f2", "running": [], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}], [{"schema": "agentik.api.live/1", "fanout": "f2", "running": "r4", "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}], [{"schema": "agentik.api.live/1", "fanout": "f2", "running": [{"run": "r4", "type": "review"}], "queued": 1, "beat": "soon", "ended": null}], [{"schema": "agentik.api.live/1", "fanout": "f2", "running": [{"run": "r4", "type": "review"}], "queued": 1, "ended": null}], [{"schema": "agentik.api.live/1", "fanout": "f2", "running": [{"run": "r4", "type": "review"}], "queued": 1, "beat": "2026-10-12T12:00:31Z", "ended": null}], [{"schema": "agentik.api.live/1", "fanout": "f2", "running": [{"run": "r4"}, {"run": "r5", "type": null}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}], [{"schema": "agentik.api.live/1", "fanout": "f2", "running": [{"run": "r4", "type": "review"}], "queued": 1, "beat": "２０２６-１０-１２T１１:５９:５０Z", "ended": null}], [{"schema": "agentik.api.live/1", "fanout": "f2", "running": [{"run": "r4", "type": "review"}], "queued": 1, "beat": "٢٠٢٦-١٠-١٢T١١:٥٩:٥٠Z", "ended": null}], [{"schema": "agentik.api.live/1", "fanout": "f2", "running": [{"run": "r4", "type": "review"}], "queued": 1, "beat": "2026-10-12T11:59:50.٥Z", "ended": null}], ["{\\"schema\\": \\"agentik.api.live/1\\", \\"fanout\\": \\"f2\\", \\"running\\": [{\\"run\\": \\"r4\\", \\"type\\": \\"review\\"}], \\"queued\\": NaN, \\"beat\\": \\"2026-10-12T11:59:50Z\\", \\"ended\\": null}"], ["{\\"schema\\": \\"agentik.api.live/1\\", \\"fanout\\": \\"f2\\", \\"running\\": [{\\"run\\": \\"r4\\", \\"type\\": \\"review\\"}], \\"queued\\": Infinity, \\"beat\\": \\"2026-10-12T11:59:50Z\\", \\"ended\\": null}"], ["{\\"schema\\": \\"agentik.api.live/1\\", \\"fanout\\": \\"f2\\", \\"running\\": [{\\"run\\": \\"r4\\", \\"type\\": \\"review\\"}], \\"queued\\": -Infinity, \\"beat\\": \\"2026-10-12T11:59:50Z\\", \\"ended\\": null}"]]'
const API = '/u/.local/state/agentik-agents/api/live/sess-1'
const apiTexts = (recs: any[]): string[] => recs.map(r => typeof r === 'string' ? r : JSON.stringify(r))

test('al5: admissionLine draws each API case as Python does', () => {
  const cases = JSON.parse(API_CASES)
  expect(cases.length).toBeGreaterThanOrEqual(6)
  for (const [entry, recs, line] of cases) expect(admissionLine(JSON.stringify(entry), NOW, '', apiTexts(recs))).toBe(line)
})

test('al5: a record set that counts nothing draws the pin line in all three forms', () => {
  const forms: Array<[string, string]> = [[BAND, BAND_LINE], [BAND_NONE, BAND_NONE_LINE], [BAND_WEEK_ONLY, BAND_WEEK_ONLY_LINE]]
  for (const [band, pin] of forms) {
    expect(admissionLine(band, NOW, '')).toBe(pin)
    for (const recs of JSON.parse(API_NONE)) expect(admissionLine(band, NOW, '', apiTexts(recs))).toBe(pin)
  }
})

// The band with `mod start` printing the lane's folder; `entries` is what fs.list answers there.
const apiBand = async (t: any, on: any, files: Record<string, string>, entries: any[] | null,
                       columns = 120, reads: string[] = []) => {
  mock.env(on, { AGENTIK_LEGACY_ABOVE_PROMPT: '1' })
  on('session.start', ($: any, e: any) => e)
  on('session.id', () => ({ value: 'sess-1' }))
  on('process.run', () => ({ value: { code: 0, stdout: JSON.stringify({ dir: DIR, api: API }), stderr: '' } }))
  on('fs.list', ($: any, e: any) => {
    if (e.path !== API || entries === null) throw new Error(`ENOENT ${e.path}`)
    return { value: entries }
  })
  on('fs.read', ($: any, e: any) => {
    if (e.path.startsWith(`${API}/`)) reads.push(e.path)
    if (!(e.path in files)) throw new Error(`ENOENT ${e.path}`)
    return { value: files[e.path] }
  })
  on('clock.now', () => ({ value: NOW }))
  on('clock.sleep', () => new Promise(() => {}))
  on('ui.invalidate', () => ({ value: undefined }))
  await t.session.start({ cwd: '/repo' })
  return texts(await t.ui.render(PROPS(columns)))
}
const entry = (name: string, kind = 'file', size = 400, isLink = false) => ({ name, kind, size, mtimeMs: 0, isLink })
const LINE3 = '5h 72% → 91% · resets 13:12 (1h12) · sub 0 · api 3 · 1 deferred · 7d 41%'

test('al5: the owner band reads the lane folder mod start names and draws the part', async (t: any, on: any) => {
  const rows = await apiBand(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: BAND, [`${API}/f1.json`]: API_REC },
                             [entry('f1.json')])
  expect(rows).toEqual(['session: ctx 62% · turns 31% · notice', LINE3])
})

const API_FILES = { [`${DIR}/meter.json`]: METER, [BAND_JSON]: BAND, [`${API}/f1.json`]: API_REC,
                    [`${API}/p.json`]: API_REC, [`${API}/d.json`]: API_REC, [`${API}/l.json`]: API_REC,
                    [`${API}/big.json`]: API_REC, [`${API}/f1.txt`]: API_REC }
const noPart = async (t: any, on: any, entries: any[] | null) => {
  const reads: string[] = []
  expect((await apiBand(t, on, API_FILES, entries, 120, reads))[1]).toBe(sub0(BAND_LINE))
  expect(reads).toEqual([])
}

test('al5: a lane folder that cannot be listed: the pin line', async (t: any, on: any) => {
  await noPart(t, on, null)
})

test('al5: an empty lane folder: the pin line', async (t: any, on: any) => {
  await noPart(t, on, [])
})

test('al5: a pipe, a folder, a link, a record past 64 KB and a name not .json are never read', async (t: any, on: any) => {
  await noPart(t, on, [entry('p.json', 'other'), entry('d.json', 'dir'), entry('l.json', 'file', 400, true),
                       entry('big.json', 'file', 65537), entry('f1.txt')])
})

test('al5: at most 16 records are read, by name', async (t: any, on: any) => {
  const files: Record<string, string> = { [`${DIR}/meter.json`]: METER, [BAND_JSON]: BAND }
  const names = Array.from({ length: 20 }, (_, i) => `f${String(i).padStart(2, '0')}.json`)
  for (const n of names) files[`${API}/${n}`] = API_REC
  const reads: string[] = []
  const rows = await apiBand(t, on, files, [...names].reverse().map(n => entry(n)), 120, reads)
  expect(reads).toEqual(names.slice(0, 16).map(n => `${API}/${n}`))
  expect(rows[1]).toContain(' · api 48 · ')
})

test('al5: the line with the part is cut to bodyColumns: 60, as Python cuts it', async (t: any, on: any) => {
  const rows = await apiBand(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: BAND, [`${API}/f1.json`]: API_REC },
                             [entry('f1.json')], 60)       // al15c: `api N` is short, so 60
  expect(LINE3.length).toBeGreaterThan(60)
  expect(rows[1]).toBe(LINE3.slice(0, 59) + '…')
})

// ---- Packet al15c-band-words: the owner's band says `sub N · api N`, this session's ----
// [band.json, session, lane records, the owner's line] each at NOW: B1 `sub N` from band.json's
// `subs` (this session's helpers in flight, zero included, while another session runs its own),
// 0 from a map or a figure that cannot be read; B2 `api N`, left out at zero and off; B3 the
// order, in the five-hour, `none` and two-account forms. tests/test_band.py reads this line and
// asserts Python's band_line, given sub_count's N, draws the same.
const SUB_CASES = '[[{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "subs": {"sess-9": 5}}, "sess-1", [], "5h 72% → 91% · resets 13:12 (1h12) · sub 0 · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "subs": {"sess-1": 1, "sess-9": 5}}, "sess-1", [], "5h 72% → 91% · resets 13:12 (1h12) · sub 1 · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "subs": {"sess-1": 3, "sess-9": 5}}, "sess-1", [], "5h 72% → 91% · resets 13:12 (1h12) · sub 3 · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "subs": {"sess-1": 3, "sess-9": 5}}, "sess-9", [], "5h 72% → 91% · resets 13:12 (1h12) · sub 5 · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "subs": {"sess-1": 3, "sess-9": 5}}, "sess-1", [{"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}, {"run": "r2", "type": "explore"}], "queued": 0, "beat": "2026-10-12T11:59:50Z", "ended": null}], "5h 72% → 91% · resets 13:12 (1h12) · sub 3 · api 2 · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "subs": {"sess-1": 3, "sess-9": 5}}, "sess-1", [{"schema": "agentik.api.live/1", "fanout": "f1", "running": [], "queued": 0, "beat": "2026-10-12T11:59:50Z", "ended": null}], "5h 72% → 91% · resets 13:12 (1h12) · sub 3 · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, "sess-1", [], "5h 72% → 91% · resets 13:12 (1h12) · sub 0 · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "subs": [3]}, "sess-1", [], "5h 72% → 91% · resets 13:12 (1h12) · sub 0 · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "subs": {"sess-1": "3"}}, "sess-1", [], "5h 72% → 91% · resets 13:12 (1h12) · sub 0 · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "subs": {"sess-1": -1}}, "sess-1", [], "5h 72% → 91% · resets 13:12 (1h12) · sub 0 · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "subs": {"sess-1": 1.5}}, "sess-1", [], "5h 72% → 91% · resets 13:12 (1h12) · sub 0 · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "subs": {"sess-1": true}}, "sess-1", [], "5h 72% → 91% · resets 13:12 (1h12) · sub 0 · 1 deferred · 7d 41%"], [{"window": "none", "slot": "Fri-1300Z", "P": null, "peak": null, "room": null, "P7": 62, "ceiling_7d": 97, "resetsAt": "2026-10-16T13:00:00+00:00", "until": "2026-10-16T13:00:00+00:00", "bound": "seven_day", "running": 3, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "subs": {"sess-1": 2, "sess-9": 5}}, "sess-1", [{"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}, {"run": "r2", "type": "explore"}], "queued": 0, "beat": "2026-10-12T11:59:50Z", "ended": null}], "no 5h window · 7d 62% · week resets Fri 13:00 (4d1h) · sub 2 · api 2"], [{"window": "none", "slot": "Fri-1300Z", "P": null, "peak": null, "room": null, "P7": 62, "ceiling_7d": 97, "resetsAt": "2026-10-16T13:00:00+00:00", "until": "2026-10-16T13:00:00+00:00", "bound": "seven_day", "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "subs": {"sess-1": 2}}, "sess-1", [], "no 5h window · 7d 62% · week resets Fri 13:00 (4d1h) · sub 2"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "subs": {"sess-1": 2}}, "sess-1", [{"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}, {"run": "r2", "type": "explore"}], "queued": 0, "beat": "2026-10-12T11:59:50Z", "ended": null}], "5h 72% → 91% · resets 13:12 (1h12) · sub 2 · api 2 · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "accounts": {"2026-10-17T05:00Z": {"P": 40, "peak": 55.2, "ceiling": 97, "resetsAt": "2026-10-12T14:30:00+00:00", "until": "2026-10-12T14:30:00+00:00", "bound": "five_hour", "running": 1, "room": 9, "deferred": 0, "P7": 81, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, "2026-10-21T22:00Z": {"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}}, "sessions": {"sess-1": "2026-10-17T05:00Z", "sess-2": "2026-10-21T22:00Z"}, "subs": {"sess-1": 1, "sess-2": 4}}, "sess-1", [], "5h 40% → 55% · resets 14:30 (2h30) · sub 1 · 7d 81%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00", "accounts": {"2026-10-17T05:00Z": {"P": 40, "peak": 55.2, "ceiling": 97, "resetsAt": "2026-10-12T14:30:00+00:00", "until": "2026-10-12T14:30:00+00:00", "bound": "five_hour", "running": 1, "room": 9, "deferred": 0, "P7": 81, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, "2026-10-21T22:00Z": {"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}}, "sessions": {"sess-1": "2026-10-17T05:00Z", "sess-2": "2026-10-21T22:00Z"}, "subs": {"sess-1": 1, "sess-2": 4}}, "sess-2", [{"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}, {"run": "r2", "type": "explore"}], "queued": 0, "beat": "2026-10-12T11:59:50Z", "ended": null}], "5h 72% → 91% · resets 13:12 (1h12) · sub 4 · api 2 · 1 deferred · 7d 41%"]]'

test('al15c: admissionLine draws each sub case as Python does', () => {
  const cases = JSON.parse(SUB_CASES)
  expect(cases.length).toBeGreaterThanOrEqual(12)
  for (const [b, id, recs, line] of cases) {
    const text = JSON.stringify(b)
    expect(admissionLine(text, NOW, id, apiTexts(recs), subCount(text, id))).toBe(line)
  }
})

test('al15c: subCount reads 0 from no band, no map, or a figure not a whole number at or above 0', () => {
  expect(subCount(null, 'sess-1')).toBe(0)
  expect(subCount('{not json', 'sess-1')).toBe(0)
  expect(subCount('{"subs": {"sess-1": 2}}', '')).toBe(0)
  expect(subCount('{"subs": {"sess-1": 2}}', 'sess-1')).toBe(2)
  expect(subCount('{"subs": {"sess-1": 1e400}}', 'sess-1')).toBe(0)
})

test('al15c: the model\'s form, no sub given, keeps the login\'s helpers part', () => {
  const [b, id] = JSON.parse(SUB_CASES)[2]
  expect(admissionLine(JSON.stringify(b), NOW, id)).toBe(BAND_LINE)
})

test('al15c: the owner band draws this session\'s sub from band.json and the lane\'s api', async (t: any, on: any) => {
  const b = { ...JSON.parse(BAND), subs: { 'sess-1': 3, 'sess-9': 5 } }
  const rows = await apiBand(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: JSON.stringify(b), [`${API}/f1.json`]: API_REC },
                             [entry('f1.json')])
  expect(rows).toEqual(['session: ctx 62% · turns 31% · notice', '5h 72% → 91% · resets 13:12 (1h12) · sub 3 · api 3 · 1 deferred · 7d 41%'])
})

test('al15c: the owner band at zero of its own and no lane: sub 0, no api part', async (t: any, on: any) => {
  const b = { ...JSON.parse(BAND), subs: { 'sess-9': 5 } }
  const rows = await apiBand(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: JSON.stringify(b) }, [])
  expect(rows[1]).toBe('5h 72% → 91% · resets 13:12 (1h12) · sub 0 · 1 deferred · 7d 41%')
})

// ---- Packet sb1-band-dollars: the lane's dollars today beside its count ----
// [band.json, lane records, spend.json (an object, its JSON text; a string, the text as it stands;
// null, no file), the line] each at NOW: D1 `$X today` from today's `day_usd`, ` · month over pace`
// past the month's pace, another day's dollars and another month's pace hidden; D3 `api · $X today`
// with no agent live, nothing at zero dollars; rounding as Python's `%.2f` and round(x, 6).
// SPEND_NONE, files that draw the count alone (D2). The lines are the API lane's report.band
// text for the same file and time; tests/test_sb1_band_dollars.py asserts band_line draws them.
const SPEND_CASES = '[[{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [{"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}, {"run": "r2", "type": "explore"}, {"run": "r3", "type": "explore"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}], {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 3.4, "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api 3 · $3.40 today · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [{"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}, {"run": "r2", "type": "explore"}, {"run": "r3", "type": "explore"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}], {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 3.4, "month": "2026-10", "month_usd": 50.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api 3 · $3.40 today · month over pace · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [{"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}, {"run": "r2", "type": "explore"}, {"run": "r3", "type": "explore"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}], {"schema": "agentik.api.spend/1", "day": "2026-10-11", "day_usd": 3.4, "month": "2026-10", "month_usd": 50.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api 3 · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [{"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}, {"run": "r2", "type": "explore"}, {"run": "r3", "type": "explore"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}], {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 3.4, "month": "2026-09", "month_usd": 50.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api 3 · $3.40 today · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [{"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}, {"run": "r2", "type": "explore"}, {"run": "r3", "type": "explore"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}], {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 3.4, "month": "2026-10", "month_usd": 50.0, "max_month_usd": null, "at": "2026-10-12T11:58:00Z"}, "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api 3 · $3.40 today · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [], {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 3.4, "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api · $3.40 today · 1 deferred · 7d 41%"], [{"window": "none", "running": 3}, [], {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 3.4, "month": "2026-10", "month_usd": 50.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, "no 5h window · 3 helpers · api · $3.40 today · month over pace"], [{"window": "none", "running": 3}, [{"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}, {"run": "r2", "type": "explore"}, {"run": "r3", "type": "explore"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}], {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 0.0, "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, "no 5h window · 3 helpers · api 3"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [], {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 0, "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [], {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 0.125, "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api · $0.12 today · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [], {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 0.375, "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api · $0.38 today · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [], {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 2.675, "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api · $2.67 today · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [], {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 1234.5, "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api · $1234.50 today · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [], {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 3, "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api · $3.00 today · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [], {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 3.4, "month": "2026-10", "month_usd": 37.096774, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api · $3.40 today · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [], {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 3.4, "month": "2026-10", "month_usd": 37.096775, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api · $3.40 today · month over pace · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [], {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 0.004, "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api · $0.00 today · 1 deferred · 7d 41%"], [{"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T13:12:00+00:00", "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe", "at": "2026-10-12T11:59:30+00:00"}, [], {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 0.005, "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, "5h 72% → 91% · resets 13:12 (1h12) · helpers 3/5 · api · $0.01 today · 1 deferred · 7d 41%"], [{"window": "none", "running": 3}, [{"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}, {"run": "r2", "type": "explore"}, {"run": "r3", "type": "explore"}], "queued": 1, "beat": "2026-10-12T11:59:50Z", "ended": null}], {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 3.4, "month": "2026-10", "month_usd": 1, "max_month_usd": 1e-09, "at": "2026-10-12T11:58:00Z"}, "no 5h window · 3 helpers · api 3 · $3.40 today · month over pace"]]'
const SPEND_NONE = '[null, "{not json", "[1, 2]", "\\"x\\"", {"schema": "agentik.api.spend/2", "day": "2026-10-12", "day_usd": 3.4, "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, {"day": "2026-10-12", "day_usd": 3.4, "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": "3.4", "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": true, "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": -1.0, "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": null, "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, {"schema": "agentik.api.spend/1", "day_usd": 3.4, "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, {"schema": "agentik.api.spend/1", "day": 20261012, "day_usd": 3.4, "month": "2026-10", "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}, "{\\"schema\\": \\"agentik.api.spend/1\\", \\"day\\": \\"2026-10-12\\", \\"day_usd\\": NaN, \\"month\\": \\"2026-10\\", \\"month_usd\\": 10.0, \\"max_month_usd\\": 100.0, \\"at\\": \\"2026-10-12T11:58:00Z\\"}", "{\\"schema\\": \\"agentik.api.spend/1\\", \\"day\\": \\"2026-10-12\\", \\"day_usd\\": Infinity, \\"month\\": \\"2026-10\\", \\"month_usd\\": 10.0, \\"max_month_usd\\": 100.0, \\"at\\": \\"2026-10-12T11:58:00Z\\"}", "{\\"schema\\": \\"agentik.api.spend/1\\", \\"day\\": \\"2026-10-12\\", \\"day_usd\\": 1e400, \\"month\\": \\"2026-10\\", \\"month_usd\\": 10.0, \\"max_month_usd\\": 100.0, \\"at\\": \\"2026-10-12T11:58:00Z\\"}"]'
const STATE = '/u/.local/state/agentik-agents/api'
const spendText = (s: any): string | null => s === null ? null : typeof s === 'string' ? s : JSON.stringify(s)

test('sb1 d1 d3: admissionLine draws each spend case as Python does', () => {
  const cases = JSON.parse(SPEND_CASES)
  expect(cases.length).toBeGreaterThanOrEqual(12)
  for (const [entry, recs, spend, line] of cases) {
    expect(admissionLine(JSON.stringify(entry), NOW, '', apiTexts(recs), null, spendText(spend))).toBe(line)
  }
  expect(spendPart(spendText(cases[0][2]), NOW)).toBe('$3.40 today')
  expect(spendPart(spendText(cases[1][2]), NOW)).toBe('$3.40 today · month over pace')
})

test('sb1 d2: a spend file that cannot be read as one draws the count alone', () => {
  const rec = apiTexts([JSON.parse(API_REC)])
  for (const s of JSON.parse(SPEND_NONE)) {
    expect(spendPart(spendText(s), NOW)).toBe(null)
    expect(admissionLine(BAND, NOW, '', rec, null, spendText(s))).toBe(BAND_LINE.replace('helpers 3/5', 'helpers 3/5 · api 3'))
    expect(admissionLine(BAND, NOW, '', [], null, spendText(s))).toBe(BAND_LINE)
  }
})

// The band with the lane's state folder listed as `state` says, its live folder as `live` says.
// `reads` gathers each read in the state folder outside its live folder, whose records the count
// itself reads: spend.json, or any other name beside it.
const spendBand = async (t: any, on: any, files: Record<string, string>, state: any[] | null,
                         live: any[] = [], reads: string[] = []) => {
  mock.env(on, { AGENTIK_LEGACY_ABOVE_PROMPT: '1' })
  on('session.start', ($: any, e: any) => e)
  on('session.id', () => ({ value: 'sess-1' }))
  on('process.run', () => ({ value: { code: 0, stdout: JSON.stringify({ dir: DIR, api: API }), stderr: '' } }))
  on('fs.list', ($: any, e: any) => {
    if (e.path === API) return { value: live }
    if (e.path !== STATE || state === null) throw new Error(`ENOENT ${e.path}`)
    return { value: state }
  })
  on('fs.read', ($: any, e: any) => {
    if (e.path.startsWith(`${STATE}/`) && !e.path.startsWith(`${STATE}/live/`)) reads.push(e.path)
    if (!(e.path in files)) throw new Error(`ENOENT ${e.path}`)
    return { value: files[e.path] }
  })
  on('clock.now', () => ({ value: NOW }))
  on('clock.sleep', () => new Promise(() => {}))
  on('ui.invalidate', () => ({ value: undefined }))
  await t.session.start({ cwd: '/repo' })
  return texts(await t.ui.render(PROPS(160)))
}
const SPEND_OVER = JSON.stringify(JSON.parse(SPEND_CASES)[1][2])

test('sb1 d1: the owner band reads spend.json beside the live folder and draws the dollars', async (t: any, on: any) => {
  const rows = await spendBand(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: BAND, [`${API}/f1.json`]: API_REC,
                                        [`${STATE}/spend.json`]: SPEND_OVER },
                               [entry('live', 'dir'), entry('spend.json')], [entry('f1.json')])
  expect(rows[1]).toBe('5h 72% → 91% · resets 13:12 (1h12) · sub 0 · api 3 · $3.40 today · month over pace · 1 deferred · 7d 41%')
})

test('sb1 d3: the dollars stay with no agent live', async (t: any, on: any) => {
  const rows = await spendBand(t, on, { [`${DIR}/meter.json`]: METER, [BAND_JSON]: BAND, [`${STATE}/spend.json`]: SPEND_OVER },
                               [entry('spend.json')], [])
  expect(rows[1]).toBe('5h 72% → 91% · resets 13:12 (1h12) · sub 0 · api · $3.40 today · month over pace · 1 deferred · 7d 41%')
})

const SPEND_LINE3 = '5h 72% → 91% · resets 13:12 (1h12) · sub 0 · api 3 · 1 deferred · 7d 41%'
const SPEND_SKIPPED: Array<[string, any[] | null]> = [['a state folder that cannot be listed', null], ['no spend.json', []],
  ['a link', [entry('spend.json', 'file', 400, true)]], ['a pipe', [entry('spend.json', 'other')]],
  ['a folder', [entry('spend.json', 'dir')]], ['a file past 4096 bytes', [entry('spend.json', 'file', 4097)]],
  ['another name', [entry('spend.json.tmp')]]]
for (const [name, state] of SPEND_SKIPPED) {
  test(`sb1 d2: ${name} is never read and draws the count alone`, async (t: any, on: any) => {
    const files = { [`${DIR}/meter.json`]: METER, [BAND_JSON]: BAND, [`${API}/f1.json`]: API_REC,
                    [`${STATE}/spend.json`]: SPEND_OVER, [`${STATE}/spend.json.tmp`]: SPEND_OVER }
    const reads: string[] = []
    expect((await spendBand(t, on, files, state, [entry('f1.json')], reads))[1]).toBe(SPEND_LINE3)
    expect(reads).toEqual([])
  })
}

const SPEND_TORN: Array<[string, string | null]> = [['a read that fails', null],
  ['a torn file', '{"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_us'], ['a read past the cap', 'x'.repeat(4097)]]
for (const [name, text] of SPEND_TORN) {
  test(`sb1 d2: ${name} draws the count alone`, async (t: any, on: any) => {
    const files: Record<string, string> = { [`${DIR}/meter.json`]: METER, [BAND_JSON]: BAND, [`${API}/f1.json`]: API_REC }
    if (text !== null) files[`${STATE}/spend.json`] = text
    expect((await spendBand(t, on, files, [entry('spend.json')], [entry('f1.json')]))[1]).toBe(SPEND_LINE3)
  })
}

// ---- Packet sd1-draft-hold: the box's draft (D1) and its restore at a successor's start (D3) ----
const DRAFT_FILE = `${DIR}/draft.json`
const PREV_DRAFT = '/state/sessions/sess-0/draft.json'
type Gate = { p: Promise<void>, go: () => void }
const gate = (): Gate => { let go: () => void = () => {}; const p = new Promise<void>(r => { go = r }); return { p, go } }
// The box's world: `log` is the disk's calls in the order they land; `clock` is the engine's
// time, `nowGate` holds the next clock.now, `writeGate` the next write; `sleeps` are the
// draft's own waits (a second or less), each let go by hand; `hangWrite` and `hangRemove`
// stall the disk for good. sw11b: `sid` and `dir` are what the next start reads (n636).
type Box = { writes: any[], removes: string[], fills: any[], toasts: string[], log: string[],
             runs: string[][], clock: number, nowGate: Gate | null, writeGate: Gate | null,
             sleeps: Array<{ ms: number, go: () => void }>, hangWrite: boolean, hangRemove: boolean,
             sid: string, dir: string }
const draftWorld = async (t: any, on: any, opts: { draft?: string, files?: Record<string, string>,
                          failWrite?: boolean, failRemove?: boolean, box?: string, held?: string, there?: string[] } = {}): Promise<Box> => {
  mock.env(on, { AGENTIK_LEGACY_ABOVE_PROMPT: '1' })
  const w: Box = { writes: [], removes: [], fills: [], toasts: [], log: [], runs: [], clock: NOW,
                   nowGate: null, writeGate: null, sleeps: [], hangWrite: false, hangRemove: false,
                   sid: 'sess-1', dir: DIR }
  const files = opts.files ?? {}
  on('session.start', ($: any, e: any) => e)
  on('session.id', () => ({ value: w.sid }))
  on('process.run', ($: any, e: any) => {
    w.runs.push(e.argv ?? e.command ?? [])
    return { value: { code: 0, stdout: JSON.stringify({ dir: w.dir, ...(opts.draft ? { draft: opts.draft } : {}),
                                                        ...(opts.held ? { held: opts.held } : {}) }), stderr: '' } }
  })
  on('fs.read', ($: any, e: any) => {
    if (!(e.path in files)) throw new Error(`ENOENT ${e.path}`)
    return { value: files[e.path] }
  })
  on('fs.list', ($: any, e: any) => {         // the folder's own names, from the files' paths
    const under = [...Object.keys(files), ...(opts.there ?? [])].filter(k => k.startsWith(`${e.path}/`)).map(k => k.slice(e.path.length + 1))
    if (under.length === 0) throw new Error(`ENOENT ${e.path}`)
    return { value: [...new Set(under.map(k => k.split('/')[0]))].map(name => ({ name, kind: under.includes(name) ? 'file' : 'dir', size: 1 })) }
  })
  on('fs.write', async ($: any, e: any) => {
    if (w.hangWrite) await new Promise(() => {})
    if (w.writeGate) { const g = w.writeGate; w.writeGate = null; await g.p }
    if (opts.failWrite) throw new Error('EACCES')
    const doc = JSON.parse(e.text)
    w.writes.push({ path: e.path, doc })
    w.log.push(`write ${doc.text}`)
    return { value: undefined }
  })
  on('fs.remove', async ($: any, e: any) => {
    if (w.hangRemove) await new Promise(() => {})
    if (opts.failRemove) throw new Error('EACCES')
    w.removes.push(e.path)
    w.log.push(`remove ${e.path}`)
    return { value: undefined }
  })
  on('prompt.read', () => ({ value: { text: opts.box ?? '', cursor: 0 } }))
  on('prompt.fill', ($: any, e: any) => { w.fills.push({ text: e.text, mode: e.mode }); return { isFilled: true } })
  on('ui.toast', ($: any, e: any) => { w.toasts.push(e.text); return { value: undefined } })
  on('prompt.edit', ($: any, e: any) => {
    const text = e.text.slice(0, e.start) + e.inputText + e.text.slice(e.end)
    return { text, cursor: e.start + e.inputText.length }
  })
  on('prompt.change', ($: any, e: any) => ({ text: e.text }))
  on('prompt.submit', ($: any, e: any) => ({ text: e.text }))
  on('clock.now', async () => {
    if (w.nowGate) { const g = w.nowGate; w.nowGate = null; await g.p }
    return { value: w.clock }
  })
  on('clock.sleep', ($: any, e: any) => new Promise<any>(r => {
    if (!(e.ms <= 1000)) return          // the band's and admission's ticks: never
    w.sleeps.push({ ms: e.ms, go: () => r({ value: undefined }) })
  }))
  on('ui.invalidate', () => ({ value: undefined }))
  await t.session.start({ cwd: '/repo' })
  return w
}
const type = (text: string, inputText: string, start = text.length, end = text.length) =>
  ({ origin: { kind: 'composer' }, text, cursor: start, start, end, inputText })
// The disk's calls run after the hook has answered: a test lets them land before it looks.
const settle = () => new Promise(r => setTimeout(r, 20))
const within = (p: Promise<any>, ms: number) =>
  Promise.race([p.then(() => 'answered'), new Promise(r => setTimeout(() => r('waiting'), ms))])

test('sd1 D1: an edit writes draft.json from the box next gives', async (t: any, on: any) => {
  const w = await draftWorld(t, on)
  const r: any = await t.prompt.edit(type('', 'h'))
  expect(r.text).toBe('h')
  await settle()
  expect(w.writes).toEqual([{ path: DRAFT_FILE, doc: { at: NOW / 1000, length: 1, text: 'h' } }])
})

test('sd1 D1: a second edit inside a second waits; the edit that empties the box writes at once', async (t: any, on: any) => {
  const w = await draftWorld(t, on)
  await t.prompt.edit(type('', 'h'))
  await settle()
  await t.prompt.edit(type('h', 'i'))
  await settle()
  expect(w.writes.length).toBe(1)
  await t.prompt.edit(type('hi', '', 0, 2))
  await settle()
  expect(w.writes.map((x: any) => x.doc.length)).toEqual([1, 0])
  w.sleeps.forEach(x => x.go())          // the trailing write the clear cancelled stays a no-op
  await settle()
  expect(w.log).toEqual(['write h', 'write '])
})

test('sd1 D1: the trailing write lands the last edit of a burst at the second', async (t: any, on: any) => {
  const w = await draftWorld(t, on)
  await t.prompt.edit(type('', 'h'))
  await settle()
  w.clock = NOW + 300
  await t.prompt.edit(type('h', 'i'))
  await settle()
  await t.prompt.edit(type('hi', '!'))
  await settle()
  expect(w.sleeps.filter(x => x.ms === 700).length).toBe(1)   // one trailing write, at the second
  w.clock = NOW + 1000
  w.sleeps.filter(x => x.ms === 700).forEach(x => x.go())
  await settle()
  expect(w.log).toEqual(['write h', 'write hi!'])
})

test('sd1 D1: a change of the box writes too', async (t: any, on: any) => {
  const w = await draftWorld(t, on)
  await t.prompt.change({ text: 'from history' })
  await settle()
  expect(w.writes).toEqual([{ path: DRAFT_FILE, doc: { at: NOW / 1000, length: 12, text: 'from history' } }])
})

test('sd1 D1: a submit removes the file, and the box it empties writes nothing after', async (t: any, on: any) => {
  const w = await draftWorld(t, on)
  await t.prompt.edit(type('', 'h'))
  await t.prompt.submit({ text: 'h', origin: { kind: 'composer' } })
  await settle()
  expect(w.removes).toEqual([DRAFT_FILE])
  await t.prompt.change({ text: '' })
  await settle()
  expect(w.log).toEqual([`remove ${DRAFT_FILE}`])
})

test('sd1 D1: a fault leaves the box', async (t: any, on: any) => {
  await draftWorld(t, on, { failWrite: true, failRemove: true })
  const r: any = await t.prompt.edit(type('ab', 'c'))
  expect(r).toEqual({ text: 'abc', cursor: 3 })
  const s: any = await t.prompt.submit({ text: 'abc', origin: { kind: 'composer' } })
  expect(s.text).toBe('abc')
})

// Fix of review 1, F1: no write lands after a submit or a clear.
test('sd1 F1: a submit while the trailing write waits on the clock: the remove is the last word', async (t: any, on: any) => {
  const w = await draftWorld(t, on)
  await t.prompt.edit(type('', 'h'))
  await settle()
  w.clock = NOW + 300
  await t.prompt.edit(type('h', 'i'))
  await settle()
  const held = gate()
  w.nowGate = held                       // the trailing write's clock.now waits
  w.sleeps.filter(x => x.ms === 700).forEach(x => x.go())
  await settle()
  await t.prompt.submit({ text: 'hi', origin: { kind: 'composer' } })
  held.go()
  await settle()
  expect(w.log).toEqual(['write h', `remove ${DRAFT_FILE}`])
})

test('sd1 F1: a clear while the trailing write waits: the empty box is the last word', async (t: any, on: any) => {
  const w = await draftWorld(t, on)
  await t.prompt.edit(type('', 's'))
  await settle()
  w.clock = NOW + 300
  await t.prompt.edit(type('s', 'k'))
  await settle()
  const held = gate()
  w.nowGate = held
  w.sleeps.filter(x => x.ms === 700).forEach(x => x.go())
  await settle()
  await t.prompt.change({ text: '' })
  held.go()
  await settle()
  expect(w.log).toEqual(['write s', 'write '])
})

test('sd1 F1: a write already on the disk when the submit comes lands before the remove', async (t: any, on: any) => {
  const w = await draftWorld(t, on)
  const held = gate()
  w.writeGate = held
  await t.prompt.edit(type('', 'h'))
  await settle()
  await t.prompt.submit({ text: 'h', origin: { kind: 'composer' } })
  await settle()
  expect(w.log).toEqual([])
  held.go()
  await settle()
  expect(w.log).toEqual(['write h', `remove ${DRAFT_FILE}`])
})

// Fix of review 1, F2: the prompt hooks never wait on the disk.
test('sd1 F2: a stalled write: the edit answers within 50 ms', async (t: any, on: any) => {
  const w = await draftWorld(t, on)
  w.hangWrite = true
  expect(await within(t.prompt.edit(type('ab', 'c')), 50)).toBe('answered')
  expect(await within(t.prompt.change({ text: 'abcd' }), 50)).toBe('answered')
})

test('sd1 F2: a stalled remove: the submit answers within 50 ms', async (t: any, on: any) => {
  const w = await draftWorld(t, on)
  await t.prompt.edit(type('', 'x'))
  await settle()
  w.hangRemove = true
  expect(await within(t.prompt.submit({ text: 'x', origin: { kind: 'composer' } }), 50)).toBe('answered')
})

test('sd1 F2: a stalled clock: the edit answers within 50 ms', async (t: any, on: any) => {
  const w = await draftWorld(t, on)
  w.nowGate = gate()
  expect(await within(t.prompt.edit(type('', 'h')), 50)).toBe('answered')
})

// Fix of review 1, O: D1's 0600, and the hold said through the state.
test('sd1 O: the write that makes the file runs mod private, once a file', async (t: any, on: any) => {
  const w = await draftWorld(t, on)
  const before = w.runs.length
  const priv = () => w.runs.slice(before).filter((a: string[]) => a[1] === 'mod' && a[2] === 'private')
  await t.prompt.change({ text: 'a' })
  await settle()
  w.clock = NOW + 2000
  await t.prompt.change({ text: 'ab' })
  await settle()
  expect(priv().map((a: string[]) => a.slice(1))).toEqual([['mod', 'private', '--session', 'sess-1']])
  await t.prompt.submit({ text: 'ab', origin: { kind: 'composer' } })
  await settle()
  w.clock = NOW + 4000
  await t.prompt.change({ text: 'c' })
  await settle()
  expect(priv().length).toBe(2)
})

const HELD_JSON = '/state/respawn/c1/held.json'
test("sd1 O: the band names the launcher's hold for this session's draft", async (t: any, on: any) => {
  const files = { [`${DIR}/meter.json`]: METER,
                  [HELD_JSON]: JSON.stringify({ reason: 'draft', since: NOW / 1000, session: 'sess-1' }) }
  await draftWorld(t, on, { files, held: HELD_JSON })
  const tree: any = await t.ui.render(PROPS(120))
  expect(textOf(tree.children[0])).toBe('session: ctx 62% · turns 31% · notice · respawn held: draft')
})

test('sd1 O: heldWord names a draft hold of this session alone', () => {
  const doc = (reason: string, session: string) => JSON.stringify({ reason, since: 1, session })
  expect(heldWord(doc('draft', 'sess-1'), 'sess-1')).toBe('respawn held: draft')
  expect(heldWord(doc('draft', 'sess-2'), 'sess-1')).toBe(null)
  expect(heldWord(doc('not-main', 'sess-1'), 'sess-1')).toBe(null)
  expect(heldWord(null, 'sess-1')).toBe(null)
  expect(heldWord('{', 'sess-1')).toBe(null)
  expect(heldWord(doc('draft', ''), '')).toBe(null)
})

test("sd1 D3: a successor's start fills the box from its predecessor's file", async (t: any, on: any) => {
  const doc = JSON.stringify({ at: NOW / 1000 - 60, length: 5, text: 'hello' })
  const w = await draftWorld(t, on, { draft: PREV_DRAFT, files: { [PREV_DRAFT]: doc } })
  expect(w.fills).toEqual([{ text: 'hello', mode: 'replace' }])
  expect(w.toasts).toEqual([DRAFT_RESTORED])
  expect(w.removes).toEqual([PREV_DRAFT])
})

test('sd1 D3: a draft older than a day is not restored', async (t: any, on: any) => {
  const doc = JSON.stringify({ at: NOW / 1000 - 2 * 86400, length: 5, text: 'hello' })
  const w = await draftWorld(t, on, { draft: PREV_DRAFT, files: { [PREV_DRAFT]: doc } })
  expect(w.fills).toEqual([])
  expect(w.toasts).toEqual([])
  expect(w.removes).toEqual([])
})

test('sd1 D3: no draft named fills nothing', async (t: any, on: any) => {
  const w = await draftWorld(t, on)
  expect(w.fills).toEqual([])
})

test('sd1 D3: an empty draft fills nothing', async (t: any, on: any) => {
  const empty = JSON.stringify({ at: NOW / 1000, length: 0, text: '' })
  const w = await draftWorld(t, on, { draft: PREV_DRAFT, files: { [PREV_DRAFT]: empty } })
  expect(w.fills).toEqual([])
})

test("sd1 D3: a box that holds the person's own text is not overwritten", async (t: any, on: any) => {
  const doc = JSON.stringify({ at: NOW / 1000 - 60, length: 5, text: 'hello' })
  const w = await draftWorld(t, on, { draft: PREV_DRAFT, files: { [PREV_DRAFT]: doc }, box: 'mine' })
  expect(w.fills).toEqual([])
  expect(w.removes).toEqual([])
})

// ---- Packet cd1-respawn-countdown: the part counts down to the launcher's end of the sitting ----
// Made-up files at T seconds: the mark at T-100, confirmed, the turn's end at T-40, `settle` 60,
// so the moment is T+20; `hold_max` 1800 from the first mark at T-100, so the ceiling is T+1700.
const T = NOW / 1000
const CD_HOME = '/state/respawn/c1'
const cdFiles = (o: Record<string, any> = {}): Record<string, string> => {
  const docs: Record<string, any> = {
    [`${DIR}/meter.json`]: JSON.parse(OLD),
    [`${DIR}/respawn.json`]: { ...JSON.parse(MARK_CHAIN), written: T - 100, chain: 'c1' },
    [`${DIR}/respawn-main.json`]: { at: T - 99, marker_sha256: '0'.repeat(64) },
    [`${DIR}/respawn-first.json`]: { session: 'sess-1', at: T - 100 },
    [`${DIR}/activity.json`]: { at: T - 41 },
    [`${DIR}/turn-ended.json`]: { at: T - 40 },
    [`${CD_HOME}/guards.json`]: { session: 'sess-1', settle: 60, hold_max: 1800, floor_until: T - 5000 },
  }
  const short: Record<string, string> = { marker: `${DIR}/respawn.json`, confirm: `${DIR}/respawn-main.json`, first: `${DIR}/respawn-first.json`, activity: `${DIR}/activity.json`, ended: `${DIR}/turn-ended.json`, guards: `${CD_HOME}/guards.json`, held: `${CD_HOME}/held.json`, meter: `${DIR}/meter.json`, band: BAND_JSON, helper: `${DIR}/helper-activity.json`, call: `${DIR}/calls/toolu_1.json`, dot: `${DIR}/calls/.tmp`, parked: `${DIR}/parked/a1.json` }
  for (const [k, v] of Object.entries(o)) {
    const at = short[k]
    if (v === undefined) delete docs[at]
    else docs[at] = typeof v === 'string' ? v : { ...(docs[at] ?? {}), ...v }
  }
  return Object.fromEntries(Object.entries(docs).map(([k, v]) => [k, typeof v === 'string' ? v : JSON.stringify(v)]))
}
// The session's line as the engine took it: its text, and each coloured run.
const cd = async (t: any, on: any, o: Record<string, any> = {}, columns = 200, row = 0, there: string[] = []) => {
  await draftWorld(t, on, { files: cdFiles(o), there, held: `${CD_HOME}/held.json` })
  const node: any = ((await t.ui.render(PROPS(columns))) as any).children[row]
  const runs = (node.children as any[]).filter(c => typeof c !== 'string').map(c => [textOf(c), c.props.color])
  return { text: textOf(node), runs }
}
const HEAD = 'session: ctx 62% · turns 31% · notice · '
const held = (reason: string, o: any = {}) => ({ reason, since: T - 30, session: 'sess-1', ...o })
const CD_HELPERS = held('helpers', { by: ['reader: one'], pid: 1, started: 1, until: T + 1330 })

const CD_WORDS: Array<[string, Record<string, any>, string, string]> = [
  ["C1: the turn's end plus settle", { ended: { at: T + 12 - 60 }, activity: { at: T - 50 } }, 'respawn in 0:12', 'yellow'],
  ['C1: over a minute', { guards: { settle: 112 } }, 'respawn in 1:12', 'yellow'],
  ['C1: an hour or more', { guards: { settle: 3765 } }, 'respawn in 1:02:05', 'yellow'],
  ['C1: part of a second is the next second', { ended: { at: T - 40.6 } }, 'respawn in 0:20', 'yellow'],
  ['C1: the floor is the later', { guards: { floor_until: T + 250 } }, 'respawn at the floor in 4:10', 'yellow'],
  ['C1: the floor held by the launcher', { guards: { floor_until: T + 250 }, held: held('floor') }, 'respawn at the floor in 4:10', 'yellow'],
  ['C1: the floor ahead, settle the later', { guards: { floor_until: T + 5 } }, 'respawn in 0:20', 'yellow'],
  ['C1: helpers hold, to their ceiling', { held: CD_HELPERS }, 'respawn held: helpers at most 22:10', 'yellow'],
  ['C1: helpers hold while the turn runs', { held: CD_HELPERS, activity: { at: T - 1 } }, 'respawn held: helpers at most 22:10', 'yellow'],
  ['C1: helpers hold, no guards', { held: { ...CD_HELPERS, until: null }, guards: undefined }, 'respawn held: helpers', 'yellow'],
  ['C1: a draft holds, to the ceiling', { held: held('draft') }, 'respawn held: draft at most 28:20', 'yellow'],
  ['C1: a draft holds, the ceiling from the mark', { held: held('draft'), first: undefined, marker: { written: T - 99.5 } }, 'respawn held: draft at most 28:21', 'yellow'],
  ['C1: a draft holds, no ceiling', { held: held('draft'), guards: { hold_max: 0 } }, 'respawn held: draft', 'yellow'],
  ['C1: a hold of another sitting', { held: held('draft', { session: 'sess-2' }) }, 'respawn in 0:20', 'yellow'],
  ['C2: 11 s is yellow', { ended: { at: T - 49 }, activity: { at: T - 50 } }, 'respawn in 0:11', 'yellow'],
  ['C2: 10 s is red', { ended: { at: T - 50 }, activity: { at: T - 51 } }, 'respawn in 0:10', 'red'],
  ['C2: the floor at 10 s is red', { guards: { floor_until: T + 10 }, ended: { at: T - 60 }, activity: { at: T - 61 } }, 'respawn at the floor in 0:10', 'red'],
  ['C2: at the moment', { ended: { at: T - 60 }, activity: { at: T - 61 } }, 'respawn in 0:00', 'red'],
  ['C2: 30 s past the moment', { ended: { at: T - 90 }, activity: { at: T - 91 } }, 'respawn in 0:00', 'red'],
  ['C2: held 11 s from the ceiling', { held: { ...CD_HELPERS, until: T + 11 }, ended: { at: T - 60 }, activity: { at: T - 61 } }, 'respawn held: helpers at most 0:11', 'yellow'],
  ['C2: held past the ceiling', { held: { ...CD_HELPERS, until: T - 1 }, activity: { at: T - 1 } }, 'respawn held: helpers', 'red'],
  ['C2: held past the ceiling, the turn just ended', { held: { ...CD_HELPERS, until: T - 1 } }, 'respawn held: helpers at most 0:20', 'red'],
  ['C2: a draft held past the ceiling', { held: held('draft'), first: { at: T - 1900 }, ended: { at: T - 70 }, activity: { at: T - 71 } }, 'respawn held: draft', 'red'],
]
// Review 1, F1: past the ceiling and the end alike, by 30 s: a hold is a live launcher's no more.
const cdOver = (s: number) => ({ ended: { at: T - 60 - s }, activity: { at: T - 61 - s }, first: { at: T - 1800 - s } })
for (const [reason, extra] of [['helpers', { by: ['a'] }], ['draft', {}]] as Array<[string, any]>)
  CD_WORDS.push([`F1: a ${reason} hold 30 s past its ceiling and its end`, { ...cdOver(30), held: held(reason, extra) }, `respawn held: ${reason}`, 'red'])
// Review 1, the question on red (H1): no helper call open, so the stamp alone holds, to a known moment.
const CD_BACK = { held: CD_HELPERS, helper: { at: T - 15 }, ended: { at: T - 70 }, activity: { at: T - 71 } }
CD_WORDS.push(
  ['H1: the last helper call closed: the stamp plus settle', CD_BACK, 'respawn in 0:45', 'yellow'],
  ['H1: its last 10 seconds', { ...CD_BACK, helper: { at: T - 50 } }, 'respawn in 0:10', 'red'],
  ["H1: the turn's end the later", { ...CD_BACK, helper: { at: T - 55 }, ended: { at: T - 40 } }, 'respawn in 0:20', 'yellow'],
  ['H1: the floor the later', { ...CD_BACK, guards: { floor_until: T + 250 } }, 'respawn at the floor in 4:10', 'yellow'],
  ['H1: the ceiling before the stamp', { ...CD_BACK, held: { ...CD_HELPERS, until: T + 12 } }, 'respawn in 0:12', 'yellow'],
  ['H1: an unfinished write is no call', { ...CD_BACK, dot: '{}' }, 'respawn in 0:45', 'yellow'],
  ['H1: a helper call open', { ...CD_BACK, call: '{}' }, 'respawn held: helpers at most 22:10', 'yellow'],
  ['H1: a helper parked', { ...CD_BACK, parked: '{}' }, 'respawn held: helpers at most 22:10', 'yellow'],
  ['H1: no stamp', { ...CD_BACK, helper: undefined }, 'respawn held: helpers at most 22:10', 'yellow'],
  ['H1: a stamp that does not parse', { ...CD_BACK, helper: '{' }, 'respawn held: helpers at most 22:10', 'yellow'],
  ['H1: a stamp that is no time', { ...CD_BACK, helper: { at: 'x' } }, 'respawn held: helpers at most 22:10', 'yellow'],
  ['H1: a stamp ahead of now', { ...CD_BACK, helper: { at: T + 5 } }, 'respawn held: helpers at most 22:10', 'yellow'],
  ['H1: the turn still running', { ...CD_BACK, activity: { at: T - 1 } }, 'respawn held: helpers at most 22:10', 'yellow'],
  ['H1: a stamp before the hold is said', { ...CD_BACK, held: undefined }, 'respawn in 0:45', 'yellow'],
  ['note 2: a helper out behind the floor', { held: held('floor'), call: '{}', guards: { floor_until: T + 84 } }, 'respawn held: helpers at most 28:20', 'yellow'],
  ['note 2: the floor past the ceiling', { held: held('floor'), call: '{}', guards: { floor_until: T + 84, hold_max: 120 } }, 'respawn at the floor in 1:24', 'yellow'])
for (const [what, o, word, color] of CD_WORDS) test(`cd1 ${what}: ${word}, no age, ${color}`, async (t: any, on: any) => {
  const got = await cd(t, on, o)
  expect(got.text).toBe(HEAD + word)
  expect(got.runs).toEqual([[word, color]])
})

// C4: each of these is the pin's line, its age kept (OLD's 180 s), its word yellow.
const CD_TODAY: Array<[string, Record<string, any>, string]> = [
  ['no guards', { guards: undefined }, 'respawn marked'],
  ['guards that do not parse', { guards: '{' }, 'respawn marked'],
  ['guards that are a list', { guards: '[]' }, 'respawn marked'],
  ["another sitting's guards", { guards: { session: 'sess-2' } }, 'respawn marked'],
  ['a settle that is no whole number', { guards: { settle: 1.5 } }, 'respawn marked'],
  ['a settle below 0', { guards: { settle: -1 } }, 'respawn marked'],
  ['a hold_max that is no number', { guards: { hold_max: '9' } }, 'respawn marked'],
  ['a floor that is no number', { guards: { floor_until: null } }, 'respawn marked'],
  ['a floor past the bound', { guards: { floor_until: T + 20000000 } }, 'respawn marked'],
  ['no turn end', { ended: undefined }, 'respawn marked'],
  ['a turn end that does not parse', { ended: 'x' }, 'respawn marked'],
  ['a turn end before the mark', { ended: { at: T - 101 } }, 'respawn marked'],
  ['a turn end in the future', { ended: { at: T + 5 } }, 'respawn marked'],
  ['a turn running since the end', { activity: { at: T - 3 } }, 'respawn marked'],
  ['no activity', { activity: undefined }, 'respawn marked'],
  ['a mark in the future', { marker: { written: T + 50 }, confirm: { at: T + 51 }, ended: { at: T + 52 } }, 'respawn marked'],
  ['a confirm in the future', { confirm: { at: T + 50 } }, 'respawn marked'],
  ['a mark of another session', { marker: { session: 'sess-2' } }, 'respawn marked'],
  ['a mark with no chain', { marker: { chain: null } }, 'respawn marked'],
  ['no confirm', { confirm: undefined }, 'respawn unconfirmed'],
  ['31 s past the moment', { ended: { at: T - 91 }, activity: { at: T - 92 } }, 'respawn marked'],
  ['a hold that does not parse', { held: '{' }, 'respawn marked'],
  ['a cap that holds it', { held: held('cap') }, 'respawn marked'],
  ['a STOP file that holds it', { held: held('stop-file') }, 'respawn marked'],
  ["a helpers' hold from the future", { held: { ...CD_HELPERS, since: T + 50 } }, 'respawn marked'],
  ["a draft's hold from the future", { held: held('draft', { since: T + 50 }) }, 'respawn held: draft'],
  ["a draft's hold with no confirm", { held: held('draft'), confirm: undefined }, 'respawn held: draft'],
]
CD_TODAY.push(
  ["a helpers' hold 31 s past its ceiling and its end", { ...cdOver(31), held: held('helpers', { by: ['a'] }) }, 'respawn marked'],
  ["a draft's hold 31 s past its ceiling and its end", { ...cdOver(31), held: held('draft') }, 'respawn held: draft'],
  ["a helper's stamp 31 s past its moment", { ...CD_BACK, helper: { at: T - 91 }, ended: { at: T - 200 }, activity: { at: T - 201 }, marker: { written: T - 300 }, confirm: { at: T - 299 } }, 'respawn marked'],
  ['a settle past its bound', { guards: { settle: 1e300 } }, 'respawn marked'],
  ['a settle just past its bound', { guards: { settle: 10000001 } }, 'respawn marked'],
  ['a hold_max past its bound', { guards: { hold_max: 10000001 } }, 'respawn marked'])
for (const [what, o, word] of CD_TODAY) test(`cd1 C4: ${what}: ${word}, as before`, async (t: any, on: any) => {
  const got = await cd(t, on, o)
  expect(got.text).toBe(`${HEAD}${word} · 180s old`)
  expect(got.runs).toEqual([[word, 'yellow']])
})

test('cd1 note 7: a held.json that is there and cannot be read: as before', async (t: any, on: any) => {
  const got = await cd(t, on, {}, 200, 0, [`${CD_HOME}/held.json`])
  expect(got).toEqual({ text: `${HEAD}respawn marked · 180s old`, runs: [['respawn marked', 'yellow']] })
})

test('cd1 H1: a calls folder that cannot be listed leaves the hold as it was', async (t: any, on: any) => {
  const files = cdFiles(CD_BACK)
  expect(respawnPart({ marker: files[`${DIR}/respawn.json`], confirm: files[`${DIR}/respawn-main.json`], held: files[`${CD_HOME}/held.json`], guards: files[`${CD_HOME}/guards.json`],
    ended: files[`${DIR}/turn-ended.json`], activity: files[`${DIR}/activity.json`], first: files[`${DIR}/respawn-first.json`], helper: files[`${DIR}/helper-activity.json`], open: null }, 'sess-1', NOW)?.word)
    .toBe('respawn held: helpers at most 22:10')
})

test('cd1 C4: no marker and no hold: no part, no colour', async (t: any, on: any) => {
  const got = await cd(t, on, { marker: undefined })
  expect(got).toEqual({ text: 'session: ctx 62% · turns 31% · notice · 180s old', runs: [] })
})

test('cd1 C4: the first mark in the future or past its bound is no ceiling', () => {
  const f = (first: any) => respawnPart({ marker: cdFiles()[`${DIR}/respawn.json`], confirm: cdFiles()[`${DIR}/respawn-main.json`], held: JSON.stringify(held('draft')),
    guards: cdFiles()[`${CD_HOME}/guards.json`], ended: null, activity: null, first: JSON.stringify(first) }, 'sess-1', NOW)
  expect(f({ session: 'sess-1', at: T + 50 })?.word).toBe('respawn held: draft')
  expect(f({ session: 'sess-1', at: 1e300 })?.word).toBe('respawn held: draft at most 28:20')   // spoilt: the mark's own
  expect(f({ session: 'sess-2', at: T - 500 })?.word).toBe('respawn held: draft at most 28:20')
})

test('cd1 C2: the part the columns would clip goes before the turns figure', async (t: any, on: any) => {
  const got = await cd(t, on, {}, HEAD.length + 14)
  expect(got.text).toBe('session: ctx 62% · respawn in 0:20 · turns 31% · noti…')
  expect(got.runs).toEqual([['respawn in 0:20', 'yellow']])
})

test('cd1 C2: the part that fits keeps its place', async (t: any, on: any) => {
  expect((await cd(t, on, {}, HEAD.length + 15)).text).toBe(`${HEAD}respawn in 0:20`)
})

test("cd1 C2: today's words keep their place where the line is clipped", async (t: any, on: any) => {
  const got = await cd(t, on, { guards: undefined }, 50)
  expect(got.text).toBe(`${HEAD}respawn m…`)
  expect(got.runs).toEqual([['respawn m…', 'yellow']])
})

// ---- C5: the week's percent alone is coloured, in each form of the line ----
const CD_WEEK: Array<[number, string]> = [[0, 'green'], [80, 'green'], [80.4, 'green'], [80.5, 'yellow'], [81, 'yellow'], [94, 'yellow'], [94.5, 'red'], [95, 'red'], [100, 'red']]
const WEEK_ENDS = { week_resets: '2026-10-14T13:00:00+00:00', at: '2026-10-12T11:59:30+00:00' }
const CD_FORMS: Array<[string, any, string]> = [
  ['five-hour', { ...JSON.parse(BAND), ...WEEK_ENDS }, '5h 72% → 91%'],
  ["the week's slot", JSON.parse(BAND_WEEK), '5h 72% → 91%'],
  ['no five-hour window', { window: 'none', until: '2026-10-14T13:00:00+00:00', running: 1, at: WEEK_ENDS.at }, 'no 5h window'],
  ['a five-hour login with no reading', { window: 'five_hour', P: null, ceiling: null, until: '2026-10-14T13:00:00+00:00', at: WEEK_ENDS.at }, '5h no reading'],
]
for (const [form, b, head] of CD_FORMS) {
  for (const [n, color] of CD_WEEK) test(`cd1 C5: ${form}, 7d ${n}: ${color}`, async (t: any, on: any) => {
    const got = await cd(t, on, { band: JSON.stringify({ ...b, P7: n }) }, 200, 1)
    expect(got.text.startsWith(head)).toBe(true)
    expect(got.runs).toEqual([[`7d ${Math.round(n)}%`, color]])
  })
  test(`cd1 C5: ${form}, no 7d figure: nothing coloured`, async (t: any, on: any) => {
    const got = await cd(t, on, { band: JSON.stringify({ ...b, P7: null }) }, 200, 1)
    expect(got.text.startsWith(head)).toBe(true)
    expect(got.text.includes('7d')).toBe(false)
    expect(got.runs).toEqual([])
  })
}

test('cd1 C5: a band of plain figures colours nothing else on either line', async (t: any, on: any) => {
  const got = await cd(t, on, { marker: undefined, band: JSON.stringify({ ...JSON.parse(BAND), P: 99, P7: 41 }) }, 200, 1)
  expect(got.runs).toEqual([['7d 41%', 'green']])
})

test('AbovePrompt band is retired by default without AGENTIK_LEGACY_ABOVE_PROMPT=1 while lifecycle hooks stay active', async (t: any, on: any) => {
  const calls: string[][] = []
  mock.env(on, {})
  on('session.start', ($: any, e: any) => e)
  on('session.id', () => ({ value: 'sess-1' }))
  on('process.run', ($: any, e: any) => {
    calls.push(e.argv ?? [])
    return { value: { code: 0, stdout: JSON.stringify({ dir: DIR }), stderr: '' } }
  })
  on('fs.read', ($: any, e: any) => {
    if (e.path === `${DIR}/meter.json`) return { value: METER }
    if (e.path === BAND_JSON) return { value: BAND }
    throw new Error(`ENOENT ${e.path}`)
  })
  on('clock.now', () => ({ value: NOW }))
  on('clock.sleep', () => new Promise(() => {}))
  on('ui.invalidate', () => ({ value: undefined }))
  on('ui.log', () => ({ value: undefined }))
  const engineNode = { type: 'engine', ref: 0 }
  on('ui.render', () => engineNode)
  await t.session.start({ cwd: '/repo' })
  const tree: any = await t.ui.render(PROPS(120))
  expect(tree?.type).toBe('engine')
  expect(JSON.stringify(tree)).not.toContain('session:')
  expect(JSON.stringify(tree)).not.toContain('no 5h window')
  expect(calls.some(a => a[1] === 'mod' && a[2] === 'start')).toBe(true)
  expect(calls.some(a => a[1] === 'admission' && a[2] === 'record')).toBe(true)
})

test('AbovePrompt band stays silent when AGENTIK_LEGACY_ABOVE_PROMPT is not 1', async (t: any, on: any) => {
  mock.env(on, { AGENTIK_LEGACY_ABOVE_PROMPT: '0' })
  on('session.start', ($: any, e: any) => e)
  on('session.id', () => ({ value: 'sess-1' }))
  on('process.run', () => ({ value: { code: 0, stdout: JSON.stringify({ dir: DIR }), stderr: '' } }))
  on('fs.read', () => { throw new Error('ENOENT') })
  on('clock.now', () => ({ value: NOW }))
  on('clock.sleep', () => new Promise(() => {}))
  on('ui.invalidate', () => ({ value: undefined }))
  const beneath = { type: 'Text', props: {}, children: ['other mod'] }
  on('ui.render', () => beneath)
  await t.session.start({ cwd: '/repo' })
  const tree: any = await t.ui.render(PROPS(120))
  expect(tree).toMatchObject(beneath)
  expect(JSON.stringify(tree)).not.toContain('session:')
})

// sw11b-session-lines: the queue's wish-list rows n636 and n637 (sd1's review 2, N2 and N3).
test("sw11b n636: a submit's remove queued before a new start lands in the old session's folder", async (t: any, on: any) => {
  const w = await draftWorld(t, on)
  const held = gate()
  w.writeGate = held
  await t.prompt.edit(type('', 'old text'))
  await settle()
  await t.prompt.submit({ text: 'old text', origin: { kind: 'composer' } })
  w.sid = 'sess-2'
  w.dir = '/state/sessions/sess-2'
  await t.session.start({ cwd: '/repo' })
  await settle()
  held.go()
  await settle()
  expect(w.writes.map((x: any) => x.path)).toEqual([DRAFT_FILE])
  expect(w.removes).toEqual([DRAFT_FILE])
})

test('sw11b n637: a clear then a keystroke while the queue is busy: the clear lands at once', async (t: any, on: any) => {
  const w = await draftWorld(t, on)
  await t.prompt.change({ text: 'a secret pasted by mistake' })
  await settle()
  w.clock = NOW + 400
  const held = gate()
  w.nowGate = held                       // the clear's clock.now waits: the queue is busy
  await t.prompt.change({ text: '' })
  await settle()
  await t.prompt.edit(type('', 'k'))
  held.go()
  await settle()
  expect(w.log).toEqual(['write a secret pasted by mistake', 'write '])
  w.clock = NOW + 1400
  w.sleeps.filter(x => x.ms === 1000).forEach(x => x.go())   // the keystroke's trailing write
  await settle()
  expect(w.log).toEqual(['write a secret pasted by mistake', 'write ', 'write k'])
})

test('sw11b n637: a keystroke that is throttled with no clear before it writes nothing early', async (t: any, on: any) => {
  const w = await draftWorld(t, on)
  await t.prompt.change({ text: 'ab' })
  await settle()
  w.clock = NOW + 400
  const held = gate()
  w.nowGate = held
  await t.prompt.change({ text: 'abc' })
  await settle()
  await t.prompt.edit(type('abc', 'd'))
  held.go()
  await settle()
  expect(w.log).toEqual(['write ab'])
})

// sw11b fix round, review 1's B1 (n636): the trailing write keeps the folder of its text.
test("sw11b B1: an old session's trailing write after a new start: the new text stays in the new folder", async (t: any, on: any) => {
  const w = await draftWorld(t, on)
  await t.prompt.change({ text: 'a1' })
  await settle()
  w.clock = NOW + 100
  await t.prompt.change({ text: 'a12' })
  await settle()                         // throttled: the old session's trailing wait
  const old = w.sleeps.splice(0)
  w.sid = 'sess-2'
  w.dir = '/state/sessions/sess-2'
  await t.session.start({ cwd: '/repo' })
  await settle()
  w.clock = NOW + 200
  await t.prompt.change({ text: 'b1' })
  await settle()
  w.clock = NOW + 300
  await t.prompt.change({ text: 'b12' })
  await settle()                         // throttled: the new session's trailing wait
  old.forEach(x => x.go())               // the old session's wait ends first
  await settle()
  w.sleeps.splice(0).forEach(x => x.go())
  await settle()
  expect(w.writes.map((x: any) => [x.path, x.doc.text])).toEqual([
    [DRAFT_FILE, 'a1'], ['/state/sessions/sess-2/draft.json', 'b1'], ['/state/sessions/sess-2/draft.json', 'b12']])
})

// sw11b fix round, review 1's B3 (n637): a clear overtaken while its own write waits on the
// clock is owed, and the throttled keystroke behind it writes it at once.
test('sw11b B3: a keystroke while the clear waits on its own write clock: the clear lands at once', async (t: any, on: any) => {
  const w = await draftWorld(t, on)
  await t.prompt.change({ text: 'a secret pasted by mistake' })
  await settle()
  w.clock = NOW + 400
  const held = gate()
  let reads = 0
  let used = false
  Object.defineProperty(w, 'nowGate', { configurable: true,   // holds the clear's second clock.now
    get: () => { if (used) return null; reads += 1; return reads >= 2 ? held : null },
    set: (v: any) => { if (v === null && reads >= 2) used = true } })
  await t.prompt.change({ text: '' })    // the clear's first clock.now answers, its write's waits
  await settle()
  await t.prompt.edit(type('', 'k'))
  held.go()
  await settle()
  expect(reads).toBe(3)
  expect(w.log).toEqual(['write a secret pasted by mistake', 'write '])
})
