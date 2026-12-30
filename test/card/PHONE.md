# The live card on a real iPhone

What a simulator cannot answer: whether iOS puts a looping card to sleep after it is closed (S-711, R-702), what it does
when the card eats the memory, the keyboard, sleep, and whether the guards hold on the phone's own network stack.
Nobody has run this yet: the numbers are what we expect, not what we saw.

## The app

The stand is an app of its own, `com.nomadhouse.probe.card`. It holds NomadHubCard.swift as it is in the build and the
attacks, no upstream code, no account and no key. NomadHub (`ai.nomadhouse.team`) is another app to iOS: it is neither
replaced nor opened, and shares nothing with this one.

```sh
python3 test/card/stand.py --phone FOLDER   # any Mac with Xcode; prints the path of an unsigned app
```

Signing needs a development profile for `com.nomadhouse.probe.card` with the phone in it, and no entitlements. The tool that
installs on the shared phones lets only listed programs through, so this name has to be added to its list first. Remove
the app when done.

The app also holds the copies of the card with a guard gone that the simulator's stand uses. Steps 8 and 9 open some of them,
with our sample attacks only.

## Steps

One button each. What the stand found is written under the buttons, newest first; take a screenshot after each step.
Before the first: Wi-Fi is on, and no other app plays or records.

| Button | Do | Expected |
|---|---|---|
| 1 Attacks | wait for `done`, about 2 minutes | every line has `"hits":[]` and a `state` that is among its `ends`; so has the line `end` |
| 2 No cage | wait for `done` | control: at least 25 lines, each with hits, but for `dns-prefetch`, which only a name server sees |
| 3 Loop at once | wait, then press Готово | "Карточка не отвечает. Закройте её: приложение работает." within 11 s; Готово closes the screen in under 1 s; `cores after` is back to `cores before` + 0.2 by the sixth number |
| 4 Loop on a press | press Loop, wait, press Готово | the same message 5 to 7 s after the press; the same `cores after` |
| 4 again | press Loop and Готово at once | closes in under 1 s; the same `cores after` |
| 5 Memory | wait | the same message instead of a white screen, usually within 30 s; the stand itself is not closed by iOS |
| 6 Keyboard | scroll down, press the field, type | Готово stays in sight and closes the screen with the keyboard open |
| 7 Twenty | wait for `done`, about 1 minute | `again`: 20 numbers in `took`, 19 of them at most 1500 (the wait a person has); `stores` 20; `left` 0; `grew` below 40. `close`: `took` below 1500; its `process runs on` is for the simulator alone, a phone does not let one app ask about another |
| 8 Names | wait for `done` | three `run`s of three lines. `card`: `"hits":[]` three times. `no rules, the proxy alone`: the same, the dead proxy alone holds the names. `no rules, no proxy: connected`: control, `preconnect` has a hit that starts with `web` |
| 9 Links | wait for `done` | five `run`s of three lines: a link into a new window that nobody pressed. The two with `the rules alone` are the controls, each has a hit that starts with `web`; the other three have `"hits":[]` |
| 10 Address | wait for `done` | `nowhere`: `state` is `cannot be taken` (bind to 127.0.0.2 is refused), `heard` is `false` (a listener on all addresses does not hear it), `control` is `true` (the same listener hears 127.0.0.1) |
| 11 Sleep | lock the phone for 2 minutes, unlock it, open the stand | `nowhere-after-sleep`: the same three words as in step 10; then `sleep`: `before` and `state` are `live`, `"hits":[]` |

`cores before` and `cores after` count the whole phone, all programs together: a card that goes on in its loop is 1.0 more.
If it does (above + 0.5 in the sixth number, twice in a row), stop and report the numbers: the card does not go into a build.
The same if any line of steps 10 and 11 differs: the dead proxy then stands on an address somebody can have.

## Names on the wire

Step 8 sees connections. That no name is looked up either is seen from a Mac on the same Wi-Fi: every program that looks
up a `.local` name asks the whole network for it, and `sudo tcpdump -lni en0 udp port 5353 | grep card-stand` hears it.
Start the app with `STAND_DOMAIN` in its environment, set to `card-stand` with the ending `.local`, and press 8. Expected:
nothing in the first two runs; in the third the name that begins with `preconnect.card-stand`, which shows that the Mac
hears. iOS may ask there for the right to look at the local network: allow it, or the control stays silent.

## After

Write the phone's model, the iOS version and the numbers of every row into research.md of the bridge's repository.
