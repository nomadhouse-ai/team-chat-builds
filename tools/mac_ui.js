// What a person would see and click on the throwaway GitHub machine (T525, T519).
// Run by tools/mac_run.py with `osascript -l JavaScript`. Prints one line of JSON.

function windows() {
  ObjC.import("CoreGraphics");
  const list = $.CGWindowListCopyWindowInfo($.kCGWindowListOptionOnScreenOnly, $.kCGNullWindowID);
  return ObjC.deepUnwrap(ObjC.castRefToObject(list)).map((w) => ({ id: w.kCGWindowNumber, owner: w.kCGWindowOwnerName }));
}

function read(element, property) {
  try {
    const value = element[property]();
    return value === null || value === undefined ? "" : String(value);
  } catch (error) {
    return "";
  }
}

// Every element of a process's windows.
function elements(name) {
  const process = Application("System Events").processes.byName(name);
  let found = [];
  for (const window of process.windows()) {
    try {
      found = found.concat(window.entireContents());
    } catch (error) {
      found.push(window);
    }
  }
  return found;
}

function describe(element) {
  return {
    role: read(element, "role"),
    name: read(element, "name"),
    title: read(element, "title"),
    description: read(element, "description"),
    value: read(element, "value").slice(0, 200),
  };
}

const labelled = (element, label) => ["name", "title", "description"].some((p) => read(element, p) === label);
// A choice's accessible name can be its title followed by its explanation.
const begins = (element, label) => ["name", "title", "description"].some((p) => read(element, p).startsWith(label));

function click(element) {
  try {
    element.actions.byName("AXPress").perform();
  } catch (error) {
    element.click();
  }
}

// The keychain's question: its text, then the password and "Always Allow", as a colleague would.
function answer(password) {
  const events = Application("System Events");
  const all = elements("SecurityAgent");
  const texts = all.filter((e) => read(e, "role") === "AXStaticText").map((e) => read(e, "value"));
  const field = all.find((e) => read(e, "role") === "AXTextField");
  const buttons = all.filter((e) => read(e, "role") === "AXButton").map((e) => read(e, "name"));
  let typed = false;
  if (field) {
    try {
      field.value = password;
      typed = true;
    } catch (error) {
      events.processes.byName("SecurityAgent").frontmost = true;
      events.keystroke(password);
      typed = true;
    }
  }
  const allow = all.find((e) => labelled(e, "Always Allow")) || all.find((e) => labelled(e, "Allow"));
  // Read before the press: the window is gone after it.
  const pressed = allow ? read(allow, "name") : "";
  if (allow) click(allow);
  return { texts, buttons, typed, pressed };
}

function run(argv) {
  const [command, ...rest] = argv;
  if (command === "windows") return JSON.stringify(windows());
  if (command === "answer") return JSON.stringify(answer(rest[0]));
  if (command === "tree") return JSON.stringify(elements(rest[0]).map(describe));
  if (command === "press") {
    // The last match: a dialog's button comes after the one that opened it.
    const pressable = elements(rest[0]).filter((e) => read(e, "role") !== "AXStaticText");
    let matches = pressable.filter((e) => labelled(e, rest[1]));
    if (!matches.length) matches = pressable.filter((e) => begins(e, rest[1]));
    if (matches.length) click(matches[matches.length - 1]);
    return JSON.stringify({ found: matches.length });
  }
  if (command === "type") {
    // Into the first text field, as a person types: a web page does not hear a value set from outside.
    const field = elements(rest[0]).find((e) => read(e, "role") === "AXTextField");
    if (!field) return JSON.stringify({ found: 0 });
    const events = Application("System Events");
    events.processes.byName(rest[0]).frontmost = true;
    click(field);
    delay(1);
    events.keystroke(rest[1]);
    delay(1);
    events.keyCode(36);
    return JSON.stringify({ found: 1 });
  }
  if (command === "escape") {
    // Closes a dialog without reading it: reading a very long page can stop answering.
    Application("System Events").keyCode(53);
    return JSON.stringify({ found: 1 });
  }
  if (command === "menu") {
    const process = Application("System Events").processes.byName(rest[0]);
    process.frontmost = true;
    click(process.menuBars[0].menuBarItems.byName(rest[1]).menus[0].menuItems.byName(rest[2]));
    return JSON.stringify({ found: 1 });
  }
  throw new Error(`unknown command: ${command}`);
}
