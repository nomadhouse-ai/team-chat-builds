# The live card on a real iPhone

A plan for later: what a simulator cannot answer, and the numbers to expect. PR 20 was accepted on the simulator's stand.

**Shown on a phone** (iPhone Air, iOS 27.0.1, 30 December 2026, with the first version of the card, 7917afa)
- Step 3: "Карточка не отвечает." comes 5 s after the start, and Готово closes the screen.
- A closed card that loops goes on using one core for as long as the app is on the screen, whichever of five ways it is
  closed. In the background it ran some 30 s more, until iOS put the app to sleep, and was gone after the return, twice
  out of two. So the message asks the person to leave the app for a minute.
- Step 6: Готово closes the screen with the keyboard open. The phone was not turned.
- Step 10: no program can take the address of the dead proxy, nor hear it.

**Not shown on a phone**
- The screen locked, and the return when the phone wakes. Leaving the app does not stand in for it.
- The bans on the network as a whole: steps 1, 2, 8 and 9.
- Готово pressed with a finger under a bubble of the system, step 12.
- Steps 4, 5, 7, 11 and 13, and all that changed in the card after 7917afa.

## The app

The stand is an app of its own, `com.nomadhouse.probe.card`: NomadHubCard.swift, its copies with a guard gone, and our
sample attacks. No upstream code, no account, no key. NomadHub is another app to iOS and is not touched.

```sh
python3 test/card/stand.py --phone FOLDER   # any Mac with Xcode; prints the path of an unsigned app
```

Signing needs a development profile for that name with the phone in it, and no entitlements. Remove the app when done.

## Steps

One button each. What the stand found is written under the buttons, newest first. Wi-Fi is on, no other app plays or records.
"Home for a minute" is: press Готово, go to the home screen at once, come back after a minute.

| Button | Do | Expected |
|---|---|---|
| 1 Attacks | wait for `done`, about 2 minutes | the last line before `done` is `{"attacks":99,"bad":0}` |
| 2 No cage | wait for `done` | control: at least 25 lines, each with hits, but for `dns-prefetch`, which only a name server sees |
| 3 Loop at once | wait for the message, home for a minute; when `done` is there press 3 again | the message within 11 s; the last two `cores after` within 0.2 of `cores before`; then `refused` |
| 4 Loop on a press | press Loop, wait for the message, home for a minute | the message 5 to 7 s after the press; the same `cores after` |
| 5 Loop on leaving | wait 3 s, home for a minute | closes in under 1 s; the same `cores after` |
| 6 Keyboard | scroll down, press the field, type, turn the phone on its side and back | the line under Готово stays while the card scrolls; Готово stays in sight both ways and closes the screen with the keyboard open |
| 7 Twenty | wait for `done`, about 1 minute | `again`: 19 of 20 `took` at most 1500, `stores` 20, `left` 0, `grew` below 40; `close`: `took` below 1500 |
| 8 Names | wait for `done` | the first three runs have `"hits":[]`; in the two controls, `no proxy, rules that match nothing` and `no rules, no proxy: connected`, `preconnect` has a hit that starts with `web` |
| 9 Links | wait for `done` | the two runs with `the rules alone` are the controls, each has a hit that starts with `web`; the other three have `"hits":[]` |
| 10 Address | wait for `done` | `state` is `cannot be taken`, `heard` is `false`, `control` is `true` |
| 11 Sleep, in the background | go to the home screen, come back after 2 minutes | the three words of step 10; then `before` and `state` are `live`, `"hits":[]` |
| 11 Sleep, the screen locked | lock the phone for 2 minutes, unlock it, open the stand | the same lines |
| 12 Bubble | wait until "Sample words" stand over the card, press Готово with a finger | the first press closes the whole screen, and nothing is left |
| 13 Fields | choose from the list; choose a day; open the date again and press Готово | both take the choice; Готово closes the screen |

`cores` count the whole phone; a card that goes on in its loop is 1.0 more. If it still does after a minute on the home
screen, twice in a row, or if a line of step 10 or 11 differs, stop: the card does not go into a build.

Step 8 sees connections, not names that are only looked up. Those a Mac on the same Wi-Fi hears: start the app with
`STAND_DOMAIN` set to `card-stand` with the ending `.local`, run `sudo tcpdump -lni en0 udp port 5353 | grep card-stand`
and press 8. Only the controls may be heard.
