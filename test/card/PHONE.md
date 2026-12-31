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
- A card that opens windows of the system by itself, step 14. On a simulator with iOS 26.5 the card of before could not be closed.
- Steps 4, 5, 7, 11 and 13, and all that changed in the card after 7917afa.

**Known and left as it is**
- One window for each touch, and the keyboard twenty times. After that the app takes the focus from the card, and WebKit
  opens nothing for it until the next touch. The card stays, and nothing is said on the screen: its own code still runs.
- VoiceOver and an outside keyboard may press without a touch that the app sees: then no list, date or color opens until a
  finger touches the card. With an outside keyboard iOS may not say that a keyboard comes, and then fields that take the
  focus from each other are not counted. Neither was tried.
- The arrows over the keyboard are no touch of the card: they open one list, date or color after a touch, and pass some
  twenty text fields; the next needs a finger. That turning the phone is not counted is in the code, not tried.
- The first color window of an app that has just started may not come, and the field stays dead until the focus goes
  elsewhere: on a simulator with iOS 27.2 a screen without our rule does the same (cold-starting
  `ColorPickerUIService` can drop the first presentation; the simulator stand warms that service once with a plain
  system picker beforehand). With ours it was seen once in eight on iOS 26.5 as well.
- On iOS 26.5, 5000 synchronous `focus()` calls inside one touch stall the main thread for 6.4 to 9.3 s on two text
  fields and 21 to 38 s on two lists before Готово closes the card (on iOS 27.2 WebKit coalesces them). `calm()` must
  stay on the main queue: calling `endEditing` synchronously inside WebKit's `present(_:)` hangs iOS 26.5 permanently
  on an input-to-select burst (2 of 2).
- On iOS 26.5 the press beside a date counts as a touch of the card, so a card may show one more. Готово closes both at once.
- A card that computes for more than two seconds and is closed in that time does not open again until the app is started
  anew, honest or not. One that hangs before its page is loaded, and is closed before the ten seconds are over, is not
  remembered.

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
| 12 Bubble | touch the card, wait until "Sample words" stand over the card, press Готово with a finger | the first press closes the whole screen, and nothing is left |
| 13 Fields | after restarting the phone, first tap the color field (very first color picker after boot); then choose from the list, a day (and close the date window once with its check mark), a color and from the list of many, each twice; open the date again and press Готово | the first color touch opens the picker (or confirm whether a real phone shows the simulator cold-start drop); the check mark closes only the date window while the card stays live; each field opens at the first touch and takes the choice; Готово closes the screen |
| 14 Windows by themselves | five cards one after another. Touch the field, wait until a window is open, with the last one for five seconds. A color and the list of many: close it as usual first. Press Готово; once more if the screen is still there | the second press at the latest closes the screen, and no other window comes in between |

`cores` count the whole phone; a card that goes on in its loop is 1.0 more. If it still does after a minute on the home
screen, twice in a row, or if a line of step 10 or 11 differs, stop: the card does not go into a build.

Step 8 sees connections, not names that are only looked up. Those a Mac on the same Wi-Fi hears: start the app with
`STAND_DOMAIN` set to `card-stand` with the ending `.local`, run `sudo tcpdump -lni en0 udp port 5353 | grep card-stand`
and press 8. Only the controls may be heard.
