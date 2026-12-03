"""Topic editing shared by the timer and the native study dashboard."""
from gi.repository import Gtk


def edit_topic(parent, store, topic=None):
    dialog = Gtk.Dialog(title='Edit study topic' if topic else 'New study topic', transient_for=parent, modal=True)
    dialog.get_style_context().add_class('widget-dialog')
    dialog.set_default_size(430, 320)
    dialog.add_buttons('Cancel', Gtk.ResponseType.CANCEL, 'Save topic', Gtk.ResponseType.OK)
    grid = Gtk.Grid(column_spacing=14, row_spacing=14, margin=20)
    name = Gtk.Entry()
    name.set_max_length(100)
    name.set_text(topic['name'] if topic else '')
    goal = Gtk.SpinButton.new_with_range(0, 10000, .25)
    goal.set_digits(2)
    goal.set_value(topic['goal_minutes']/60 if topic else 0)
    status = Gtk.ComboBoxText()
    for value, title in [('ongoing', 'Ongoing'), ('completed', 'Completed'), ('archived', 'Archived')]:
        status.append(value, title)
    status.set_active_id(topic['status'] if topic else 'ongoing')
    notes = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR)
    notes.get_buffer().set_text(topic['notes'] if topic else '')
    scroll = Gtk.ScrolledWindow()
    scroll.set_min_content_height(75)
    scroll.add(notes)
    error = Gtk.Label(xalign=0, wrap=True)
    for row, (title, field) in enumerate([('Topic', name), ('Time goal (hours)', goal), ('Status', status), ('Notes', scroll)]):
        grid.attach(Gtk.Label(label=title, xalign=0), 0, row, 1, 1)
        grid.attach(field, 1, row, 1, 1)
    grid.attach(Gtk.Label(label='A zero goal means no target. Time progress does not measure mastery.', xalign=0, wrap=True), 0, 4, 2, 1)
    grid.attach(error, 0, 5, 2, 1)
    dialog.get_content_area().add(grid)
    dialog.show_all()
    identifier = None
    while dialog.run() == Gtk.ResponseType.OK:
        try:
            buffer = notes.get_buffer()
            identifier = store.save_topic(name.get_text(), goal.get_value()*60, status.get_active_id(),
                buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True), topic['id'] if topic else None)
            break
        except ValueError as failure:
            error.set_text(str(failure))
    dialog.destroy()
    return identifier
