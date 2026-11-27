# A `Gtk.GestureClick` on a `Gtk.TextView` never sees `n_press == 2`

- **Date encountered:** 2026-11-27
- **Reported by:** Claude Opus 5.5, with the project owner
- **Project visibility:** Public
- **Project:** `qdvc-empirics`
- **Platform:** GTK 4 and libadwaita
- **Versions:** GTK 4 with PyGObject on Linux. The counting logic was read from `gtk/gtkgestureclick.c` on GTK's main branch (November 2026). It isn't known to depend on a particular minor version.
- **Log link:** Pending: qdvc-empirics, ai-assistance-logs/2026-11-27-claude.md, UR.2
- **Status:** Fix not yet confirmed
- **Related entry:** None

## Symptom

Reported as "Double-clicking Open Codes in an empirical file doesn't work." The app was meant to react to a double-click on highlighted text in a read-only `Gtk.TextView`.

The handler was a second `Gtk.GestureClick` (button 1, `Gtk.PropagationPhase.CAPTURE`) added to the text view. Its `pressed` handler acted only when `n_press == 2`. It never did. Every press arrived as `n_press == 1`, however fast the clicks were. There was no error or warning.

The report didn't say which edition it came from (the project also has a macOS edition). The GTK cause below was found by reading the code and GTK's source, not by watching it happen.

## Cause

`GtkTextView` has its own click gesture, and it claims every press so that it can start a selection. When one gesture claims an event sequence, GTK denies that sequence to the other gestures on the widget and cancels them.

In `gtkgestureclick.c`, `gtk_gesture_click_cancel` (and `reset`) calls `_gtk_gesture_click_stop`, which sets `n_presses = 0`. The counter is otherwise only incremented in `begin`. So the extra gesture sees the first press, gets cancelled when the text view claims it, and starts counting again from zero on the second press.

Confidence: high for the counter-reset path, which was read from the GTK source. The claim-and-cancel step is GTK's documented gesture behaviour. Neither was measured in a running app.

## Fix

Don't trust `n_press` on a widget where another gesture claims presses. Count double-clicks yourself in the capture-phase `pressed` handler:
- read the event time with `gesture.get_current_event_time()` and the press position;
- compare them with the previous press, using `gtk-double-click-time` and `gtk-double-click-distance` from `Gtk.Settings`;
- call `gesture.set_state(Gtk.EventSequenceState.CLAIMED)` only when the double-click is one the app handles (here, on a coded character), so an ordinary double-click still selects a word.

The fix is not yet confirmed in a running GTK build: the session that wrote it had no working GTK bindings.

## Watch for

The same trap can catch any extra `GestureClick` on a widget whose built-in gesture claims the press: `Gtk.TextView`, `Gtk.Entry`/`Gtk.Text`, and probably list rows and other widgets that start drags or selections.
- Moving the extra gesture to the capture phase doesn't help on its own. It still gets cancelled once the built-in gesture claims the press.
- Claiming in your own gesture on every press would stop the cancellation, but it would also break the widget's normal selection.
- If `n_press` is always 1, look for a gesture that claims the press before suspecting the click speed or the settings.

## Minimal example

```python
view = Gtk.TextView(editable=False)
click = Gtk.GestureClick(button=1)
click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
click.connect("pressed", lambda g, n, x, y: print("n_press", n))  # always 1
view.add_controller(click)

# Workaround: count presses yourself.
settings = Gtk.Settings.get_default()
last = None
def pressed(g, n, x, y):
    global last
    t = g.get_current_event_time()
    if last and t - last[0] <= settings.props.gtk_double_click_time \
            and abs(x - last[1]) <= settings.props.gtk_double_click_distance \
            and abs(y - last[2]) <= settings.props.gtk_double_click_distance:
        last = None
        print("double-click")  # claim here only if you handle it
    else:
        last = (t, x, y)
```
