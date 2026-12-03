"""Add personal audio without blocking the timer or opening a browser."""
import threading
from gi.repository import Gtk, GLib
from focus_sources import AUDIO_SUFFIXES, online_url


class AddAudioDialog(Gtk.Dialog):
    def __init__(self, parent, library, on_added):
        super().__init__(title='Add background audio', transient_for=parent, modal=True)
        self.library, self.on_added = library, on_added
        self.busy = False
        self.closed = False
        self.get_style_context().add_class('widget-dialog')
        self.set_default_size(440, 320)
        self.add_buttons('Cancel', Gtk.ResponseType.CANCEL, 'Add sound', Gtk.ResponseType.OK)
        grid = Gtk.Grid(column_spacing=12, row_spacing=14, margin=20)
        self.grid = grid
        self.kind = Gtk.ComboBoxText()
        self.kind.append('recorded', 'Audio file · copy for offline use')
        self.kind.append('online', 'Online audio · direct stream URL')
        self.kind.set_active_id('recorded')
        self.name = Gtk.Entry(placeholder_text='For example: Gentle rain')
        self.name.set_max_length(80)
        self.file = Gtk.FileChooserButton(title='Choose an audio recording', action=Gtk.FileChooserAction.OPEN)
        audio_filter = Gtk.FileFilter()
        audio_filter.set_name('Audio files')
        for suffix in AUDIO_SUFFIXES:
            audio_filter.add_pattern('*' + suffix)
            audio_filter.add_pattern('*' + suffix.upper())
        self.file.add_filter(audio_filter)
        self.file.connect('file-set', self._file_selected)
        self.url = Gtk.Entry(placeholder_text='https://example.org/rain.mp3')
        self.url.set_input_purpose(Gtk.InputPurpose.URL)
        self.hint = Gtk.Label(xalign=0)
        self.hint.set_line_wrap(True)
        self.hint.set_max_width_chars(48)
        self.error = Gtk.Label(xalign=0)
        self.error.set_line_wrap(True)
        self.error.set_max_width_chars(48)
        grid.attach(Gtk.Label(label='Source', xalign=0), 0, 0, 1, 1)
        grid.attach(self.kind, 1, 0, 1, 1)
        grid.attach(Gtk.Label(label='Name', xalign=0), 0, 1, 1, 1)
        grid.attach(self.name, 1, 1, 1, 1)
        grid.attach(self.file, 0, 2, 2, 1)
        grid.attach(self.url, 0, 3, 2, 1)
        grid.attach(self.hint, 0, 4, 2, 1)
        grid.attach(self.error, 0, 5, 2, 1)
        self.get_content_area().add(grid)
        self.kind.connect('changed', self._kind_changed)
        self.connect('response', self._response)
        self.connect('delete-event', lambda *_: self.busy)
        self.connect('destroy', self._destroyed)
        self.show_all()
        self._kind_changed()

    def _destroyed(self, *_):
        self.closed = True

    def _kind_changed(self, *_):
        recorded = self.kind.get_active_id() == 'recorded'
        self.file.set_visible(recorded)
        self.url.set_visible(not recorded)
        self.hint.set_text('Choose a recording up to 200 MB. A private copy stays available offline.' if recorded else
                           'Paste a direct MP3/Ogg/FLAC audio URL or radio stream. Website, YouTube and Spotify links do not play here. Internet is used only when you press Play.')
        self.error.set_text('')

    def _file_selected(self, *_):
        if not self.name.get_text().strip() and self.file.get_filename():
            from pathlib import Path
            self.name.set_text(Path(self.file.get_filename()).stem[:80])

    def _response(self, _dialog, response):
        if self.busy:
            return
        if response != Gtk.ResponseType.OK:
            self.destroy()
            return
        name = self.name.get_text().strip()
        if not name:
            self.error.set_text('Give this sound a short name.')
            return
        if self.kind.get_active_id() == 'online':
            try:
                item = self.library.add_url(name, online_url(self.url.get_text()))
                self.on_added(item)
                self.destroy()
            except (ValueError, OSError) as error:
                self.error.set_text(str(error))
            return
        filename = self.file.get_filename()
        if not filename:
            self.error.set_text('Choose an audio file first.')
            return
        self.busy = True
        self.grid.set_sensitive(False)
        self.set_response_sensitive(Gtk.ResponseType.OK, False)
        self.set_response_sensitive(Gtk.ResponseType.CANCEL, False)
        self.error.set_text('Copying audio… the timer continues running.')

        def copy():
            try:
                item = self.library.import_file(name, filename)
                GLib.idle_add(self._import_done, item, None)
            except (OSError, ValueError) as error:
                GLib.idle_add(self._import_done, None, str(error))
        threading.Thread(target=copy, daemon=True, name='focus-audio-import').start()

    def _import_done(self, item, error):
        if self.closed:
            return False
        self.busy = False
        if error:
            self.grid.set_sensitive(True)
            self.set_response_sensitive(Gtk.ResponseType.OK, True)
            self.set_response_sensitive(Gtk.ResponseType.CANCEL, True)
            self.error.set_text(error)
        else:
            self.on_added(item)
            self.destroy()
        return False
