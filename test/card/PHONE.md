# The live card on a real iPhone

What a simulator cannot answer: when iOS stops a card that loops after it is closed (S-711, R-702), whether a
finger reaches Готово under a window of the system, the keyboard, sleep, and whether the guards hold on the phone's own
network stack. A card that eats the memory is not tried here: iOS could close the programs of the phone's owner. What the
app does when the system takes the card's process away is shown on a simulator (`death` and `busy-death`).
Steps 3, 6 and 10 were tried on an iPhone Air with iOS 27.0.1 on 30 December 2026. The other numbers are what we expect.

What step 3 showed there: closing the screen does not stop a loop. The phone went from 0.1 to 0.3 busy cores to 1.1 to 1.2, and
stayed there for as long as the app was on the screen. Four other ways to close gave the same: the web view kept for another
minute, an empty page first, no question left open, and the first and the last together. With the app in the background
the loop ran for some 30 seconds more, until iOS put the app to sleep, and was gone after the return, twice out of two.
So the message asks the person to leave the app for a minute, and a card that stopped answering does not open again
before the app is started anew: each opening would take one more core.

## The app

The stand is an app of its own, `com.nomadhouse.probe.card`. It holds NomadHubCard.swift as it is in the build and the
attacks, no upstream code, no account and no key. NomadHub (`ai.nomadhouse.team`) is another app to iOS: it is neither
replaced nor opened, and shares nothing with this one.

```sh
python3 test/card/stand.py --phone FOLDER   # any Mac with Xcode; prints the path of an unsigned app
```

Signing needs a development profile for `com.nomadhouse.probe.card` with the phone in it, and no entitlements. Remove the
app when done.

The app also holds the copies of the card with a guard gone that the simulator's stand uses. Steps 8 and 9 open some of them,
with our sample attacks only. The bridge's table of links (links.json) is for the simulator alone.

## Steps

One button each. What the stand found is written under the buttons, newest first; take a screenshot after each step.
Before the first: Wi-Fi is on, and no other app plays or records.

| Button | Do | Expected |
|---|---|---|
| 1 Attacks | wait for `done`, about 2 minutes | the last line before `done` is `{"attacks":99,"bad":0}`: nothing got out and every card ended as it may |
| 2 No cage | wait for `done` | control: at least 25 lines, each with hits, but for `dns-prefetch`, which only a name server sees |
| 3 Loop at once | wait, then press Готово | "Карточка не отвечает. Закройте её и сверните приложение на минуту: иначе она тратит батарею." within 11 s; Готово closes the screen in under 1 s. Go to the home screen at once, for a minute, and come back: the first three `cores after` are 1.0 above `cores before`, the last two within 0.2 of it. When `done` is there press 3 again: `refused` |
| 4 Loop on a press | press Loop, wait, press Готово | the same message 5 to 7 s after the press; home for a minute, and the same `cores after` |
| 4 again | press Loop and Готово at once | closes in under 1 s; home for a minute, and the same `cores after` |
| 5 Loop on leaving | wait 3 s, press Готово | the card loops only when it is told that it leaves: closes in under 1 s; home for a minute, and the same `cores after` |
| 6 Keyboard | scroll down, press the field, type, turn the phone on its side and back | the line under Готово stays while the card scrolls; Готово stays in sight both ways, and closes the screen with the keyboard open |
| 7 Twenty | wait for `done`, about 1 minute | `again`: 20 numbers in `took`, 19 of them at most 1500 (the wait a person has); `stores` 20; `left` 0; `grew` below 40. `close`: `took` below 1500; its `process runs on` is for the simulator alone, a phone does not let one app ask about another |
| 8 Names | wait for `done` | five `run`s of three lines. `card`: `"hits":[]` three times. `no rules, the proxy alone`: the same, the dead proxy alone holds the names. `no proxy, the rules alone`: the same, so do the rules. The controls are `no proxy, rules that match nothing` and `no rules, no proxy: connected`: `preconnect` has a hit that starts with `web` |
| 9 Links | wait for `done` | five `run`s of three lines: a link into a new window that nobody pressed. The two with `the rules alone` are the controls, each has a hit that starts with `web`; the other three have `"hits":[]` |
| 10 Address | wait for `done` | `nowhere`: `state` is `cannot be taken` (bind to 127.0.0.2 is refused), `heard` is `false` (a listener on all addresses does not hear it), `control` is `true` (the same listener hears 127.0.0.1) |
| 11 Sleep, in the background | go to the home screen, wait 2 minutes, open the stand again | `nowhere-after-sleep`: the same three words as in step 10; then `sleep`: `before` and `state` are `live`, `"hits":[]` |
| 11 Sleep, the screen locked | lock the phone for 2 minutes, unlock it, open the stand | **not checked.** The same lines are expected. Going to the home screen does not stand in for it: the screen and Wi-Fi stay awake there |
| 12 Bubble | the cage of this copy lets a bubble of the system through; wait until "Sample words" stand over the card, press Готово with a finger | the first press closes the whole screen, and nothing of the card or the bubble is left |
| 13 Fields | press the list, choose "two"; press the date, choose another day; open the date again and press Готово | both open and take the choice; Готово closes the screen |

`cores before` and `cores after` count the whole phone, all programs together: a card that goes on in its loop is 1.0 more.
If it still does after a minute on the home screen (above + 0.5 in the last number, twice in a row), stop and report the
numbers: the card does not go into a build.
The same if any line of steps 10 and 11 differs: the dead proxy then stands on an address somebody can have.

## Names on the wire

Step 8 sees connections. That no name is looked up either is seen from a Mac on the same Wi-Fi: every program that looks
up a `.local` name asks the whole network for it, and `sudo tcpdump -lni en0 udp port 5353 | grep card-stand` hears it.
Start the app with `STAND_DOMAIN` in its environment, set to `card-stand` with the ending `.local`, and press 8. Expected:
nothing in the first two runs; in the third the name that begins with `preconnect.card-stand`, which shows that the Mac
hears. iOS may ask there for the right to look at the local network: allow it, or the control stays silent.

## After

Write the phone's model, the iOS version and the numbers of every row into research.md of the bridge's repository.
