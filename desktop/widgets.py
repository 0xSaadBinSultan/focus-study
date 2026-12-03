#!/usr/bin/env python3
"""Laptop health and focus timer for the XFCE desktop."""
import fcntl
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk,Gdk,GLib,Pango
from desktop import DesktopFrame,label,button,open_path
from models import HealthSampler,FocusTimer,age,human
from storage import STATE,CONFIG,read,write

class HealthWidget(DesktopFrame):
    def __init__(self,poll=True):
        super().__init__('health','Laptop health',(310,340),(285,300),(.46875,.295))
        self.sampler=HealthSampler();self.sample_data={}
        hero=Gtk.Box(spacing=12);left=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=4)
        self.battery_value=label('—','large');self.battery_status=label('Reading battery…','muted')
        left.pack_start(self.battery_value,False,False,0);left.pack_start(self.battery_status,False,False,0);hero.pack_start(left,True,True,0)
        self.battery_icon=Gtk.DrawingArea();self.battery_icon.set_size_request(70,40);self.battery_icon.connect('draw',self.draw_battery);hero.pack_end(self.battery_icon,False,False,0)
        self.panel.pack_start(hero,False,False,0);self.meters={}
        for name in ('CPU','Memory','Disk'):
            box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=5);row=Gtk.Box(spacing=8)
            title=label(name);value=label('—');row.pack_start(title,True,True,0);row.pack_end(value,False,False,0)
            meter=Gtk.ProgressBar();box.pack_start(row,False,False,0);box.pack_start(meter,False,False,0);self.panel.pack_start(box,False,False,0);self.meters[name]=(title,value,meter)
        foot=Gtk.Box(spacing=8);self.backup=label('Reading backup…','muted',True);foot.pack_start(self.backup,True,True,0);foot.pack_end(button('Details',self.details),False,False,0);self.panel.pack_end(foot,False,False,0)
        self.menu_items=[('Open maintenance report',self.open_report),('Refresh',self.update)]
        self.finish();self.update()
        if poll:GLib.timeout_add_seconds(3,self.update)
    def update(self):
        try:self.sample_data=self.sampler.sample()
        except (OSError,ValueError,KeyError):self.backup.set_text('Health readings unavailable');return True
        data=self.sample_data;b=data['battery']
        self.battery_value.set_text(f"{b['percent']:.0f}%" if b and b['percent'] is not None else 'AC')
        status=b['status'] if b else 'No battery detected'
        if b and b['hours'] is not None:status=f"About {int(b['hours'])} h {round(b['hours']%1*60):02d} min left"
        self.battery_status.set_text(status);self.battery_icon.queue_draw()
        cpu=data['cpu'];temp=data['temperature'];title,value,meter=self.meters['CPU'];title.set_text('CPU'+(f' · {temp:.0f}°C' if temp is not None else ''))
        value.set_text(f'{cpu:.0f}%' if cpu is not None else 'Sampling…');meter.set_fraction((cpu or 0)/100)
        title,value,meter=self.meters['Memory'];value.set_text(human(data['memory_used'])+' / '+human(data['memory_total']));meter.set_fraction(data['memory_used']/data['memory_total'])
        title,value,meter=self.meters['Disk'];value.set_text(human(data['disk_free'])+' free');meter.set_fraction(1-data['disk_free']/data['disk_total'])
        for title,value,meter in self.meters.values():meter.set_tooltip_text(title.get_text()+': '+value.get_text())
        backup=data['backup'];last=backup.get('last_success');stage=backup.get('stage','not configured')
        text=('Verified copy · '+age(last)) if last else 'No verified backup yet'
        if stage=='failed':text='Backup failed · '+age(last)
        elif stage in ('scanning','uploading','verifying'):text=stage.capitalize()+' · last '+age(last)
        self.backup.set_text(text);self.backup.set_tooltip_text('Personal backup: '+stage+'\nLast verified success: '+(last or 'not recorded'))
        return True
    def draw_battery(self,area,cr):
        cr.set_line_width(2);cr.set_source_rgb(.70,.74,.81);cr.rectangle(3,7,57,28);cr.stroke();cr.rectangle(63,16,3,10);cr.fill()
        b=self.sample_data.get('battery');fraction=max(0,min(1,(b.get('percent') or 0)/100)) if b else 0
        cr.set_source_rgb(.718,.710,1);cr.rectangle(8,12,47*fraction,18);cr.fill();return False
    def details(self):
        self.update();d=self.sample_data
        if not d:return self.message('Laptop health','Current readings are unavailable.')
        report=read(Path.home()/'.local/state/laptop-kit/reports/maintenance-latest.json');checks=report.get('health',{}).get('checks',{})
        b=d['battery'];backup=d['backup'];lines=['Live readings',f"VMware modules: {'vmmon + vmnet loaded' if d['vmware_ready'] else 'not both loaded'}",f"Disk free: {human(d['disk_free'])}"]
        if b and b['health'] is not None:lines.append(f"Battery health: {b['health']:.1f}% of design capacity")
        lines.extend(['','Personal backup','Last verified copy: '+str(backup.get('last_success') or 'not recorded'),'Current run: '+backup.get('stage','not configured')])
        if backup.get('restore_test'):lines.append('Current run restore test: '+('passed' if backup['restore_test'].get('passed') else 'not passed'))
        else:lines.append('Current run restore-test result: not recorded yet')
        lines.extend(['','Cached maintenance report: '+str(report.get('created') or 'unavailable')])
        for name in ('failed_system_services','failed_user_services'):
            check=checks.get(name);text='unavailable' if not check else check.get('text') or ('none recorded' if check.get('exit')==0 else 'check unavailable')
            lines.append(name.replace('_',' ')+': '+text)
        self.message('Laptop health details','\n'.join(lines))
    def open_report(self):
        path=Path.home()/'.local/state/laptop-kit/reports/maintenance-latest.html'
        if path.is_file():open_path(path)
        else:self.message('Maintenance report','No report is available yet. Run maintenance-report to generate one.')

class FocusWidget(DesktopFrame):
    def __init__(self, poll=True, timer=None, audio_sink='autoaudiosink', sync_enabled=True):
        super().__init__('focus', 'Focus timer', (340, 530), (250, 220), (.46875, .59))
        self.timer = timer or FocusTimer()
        from study_runtime import SyncScheduler
        self.study_sync = SyncScheduler(enabled=sync_enabled and poll)
        self.topic_pickers = []
        self.updating_topics = False
        self.topic_refresh_at = 0
        self.topic_today = {}
        from focus_notifications import FocusAlerts
        self.alerts = FocusAlerts(self.start_ready_phase, sink=audio_sink)
        self.completion_text = ''
        self.panel.set_spacing(10)
        self.audio_requested = False
        self.audio_paused = False
        self.audio_error = ''
        self.audio = None
        self.media_controls = None
        self.audio_dialog = None
        self.sound_path = CONFIG / 'focus-sound.json'
        saved_sound = read(self.sound_path)
        self.sound_prefs = {'sound': 'rain', 'volume': .3, 'focus_only': False,
                            'mode': 'recorded', 'selections': {}, 'completion_sound': True,
                            **(saved_sound if isinstance(saved_sound, dict) else {})}
        try:
            from focus_sources import AudioLibrary, MODES
            from focus_audio import FocusAudio
            self.library = AudioLibrary(config=CONFIG / 'focus-library.json')
            if self.sound_prefs['mode'] not in MODES:
                self.sound_prefs['mode'] = 'recorded'
            if not isinstance(self.sound_prefs['selections'], dict):
                self.sound_prefs['selections'] = {}
            self.sound_names = self.library.choices(self.sound_prefs['mode'])
            if self.sound_prefs['sound'] not in self.sound_names:
                self.sound_prefs['sound'] = 'rain'
            self.sound_prefs['volume'] = max(0, min(1, float(self.sound_prefs['volume'])))
            self.audio = FocusAudio('rain', self.sound_prefs['volume'], self.on_audio_error, audio_sink)
            self.apply_audio_source()
        except (ImportError, ValueError, RuntimeError, TypeError, OSError, GLib.Error) as error:
            if self.audio:
                self.audio.close()
            self.audio = None
            self.sound_names = {'rain': 'Rain'}
            self.sound_prefs.update(sound='rain', volume=.3, mode='generated')
            self.audio_error = 'Audio unavailable: ' + str(error)
        try:
            from focus_media import FocusMedia
            self.media_controls = FocusMedia(self)
        except (ImportError, GLib.Error):
            pass
        self.ring = Gtk.DrawingArea()
        self.ring.set_size_request(140, 128)
        self.ring.connect('draw', self.draw_ring)
        overlay = Gtk.Overlay()
        overlay.add(self.ring)
        face = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        face.set_halign(Gtk.Align.CENTER)
        face.set_valign(Gtk.Align.CENTER)
        self.time_label = label('', 'large')
        self.time_label.set_xalign(.5)
        self.mode_label = label('', 'muted')
        self.mode_label.set_xalign(.5)
        face.pack_start(self.time_label, False, False, 0)
        face.pack_start(self.mode_label, False, False, 0)
        overlay.add_overlay(face)
        overlay.set_overlay_pass_through(face, True)
        self.panel.pack_start(overlay, True, True, 0)
        self.cycle = label('', 'muted')
        self.cycle.set_xalign(.5)
        self.panel.pack_start(self.cycle, False, False, 0)
        actions = Gtk.Box(spacing=8)
        actions.set_halign(Gtk.Align.CENTER)
        self.toggle_button = button('Start focus', self.toggle, True)
        actions.pack_start(self.toggle_button, False, False, 0)
        restart = button('↺', self.reset)
        restart.set_tooltip_text('Restart this session without clearing your completed sessions')
        actions.pack_start(restart, False, False, 0)
        skip = button('Skip', self.skip)
        skip.set_tooltip_text('Skip this phase; skipped focus time does not count as completed')
        actions.pack_start(skip, False, False, 0)
        self.panel.pack_start(actions, False, False, 0)
        self.panel.pack_start(self.topic_row(), False, False, 0)
        source_row = Gtk.Box(spacing=8)
        self.source_picker = Gtk.ComboBoxText()
        for key, name in {'recorded': 'Real recordings · offline', 'online': 'Online audio · internet',
                          'generated': 'Generated sounds · offline'}.items():
            self.source_picker.append(key, name)
        self.source_picker.set_active_id(self.sound_prefs['mode'])
        self.source_picker.set_hexpand(True)
        self.source_picker.set_tooltip_text('Choose real recordings, internet audio or generated noise')
        self.source_picker.connect('changed', self.change_source)
        source_row.pack_start(self.source_picker, True, True, 0)
        self.add_audio_button = button('+', self.add_audio)
        self.add_audio_button.set_tooltip_text('Add your own audio file or online stream')
        self.add_audio_button.set_sensitive(hasattr(self, 'library'))
        source_row.pack_end(self.add_audio_button, False, False, 0)
        self.panel.pack_start(source_row, False, False, 0)
        sound_row = Gtk.Box(spacing=8)
        self.sound_picker = Gtk.ComboBoxText()
        self.sound_picker.set_hexpand(True)
        for key, name in self.sound_names.items():
            self.sound_picker.append(key, name)
        self.sound_picker.set_active_id(self.sound_prefs['sound'])
        self.sound_picker.set_tooltip_text('Background sound selection')
        self.sound_picker.connect('changed', self.change_sound)
        sound_row.pack_start(self.sound_picker, True, True, 0)
        self.sound_button = button('Play', self.toggle_sound)
        self.sound_button.set_sensitive(self.audio is not None)
        self.sound_button.set_tooltip_text('Play or pause the background sound')
        sound_row.pack_end(self.sound_button, False, False, 0)
        self.next_sound_button = button('↻', self.next_online_sound)
        self.next_sound_button.set_tooltip_text('Shuffle to another online recording of this type')
        self.next_sound_button.set_no_show_all(True)
        sound_row.pack_end(self.next_sound_button, False, False, 0)
        self.panel.pack_start(sound_row, False, False, 0)
        volume_row = Gtk.Box(spacing=8)
        volume_row.pack_start(label('Volume', 'muted'), False, False, 0)
        self.volume = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        self.volume.set_draw_value(False)
        self.volume.set_value(self.sound_prefs['volume'] * 100)
        self.volume.set_hexpand(True)
        self.volume.set_tooltip_text('Background sound volume')
        self.volume.connect('value-changed', self.change_volume)
        volume_row.pack_start(self.volume, True, True, 0)
        self.panel.pack_start(volume_row, False, False, 0)
        self.focus_only = Gtk.CheckButton(label='Only during focus')
        self.focus_only.set_active(bool(self.sound_prefs['focus_only']))
        self.focus_only.set_tooltip_text('Pause sound during breaks and whenever the focus timer is paused')
        self.focus_only.connect('toggled', self.change_focus_only)
        self.panel.pack_start(self.focus_only, False, False, 0)
        self.sound_status = label('', 'muted', True)
        self.sound_status.set_tooltip_text('Real recordings and generated sounds work offline. Online audio uses the internet only while playing. Earbud play/pause controls sound without pausing your timer.')
        self.panel.pack_start(self.sound_status, False, False, 0)
        foot = Gtk.Box(spacing=8)
        self.today = label('', 'muted')
        foot.pack_start(self.today, True, True, 0)
        foot.pack_end(button('Settings', self.settings), False, False, 0)
        self.panel.pack_end(foot, False, False, 0)
        self.menu_items = [
            ('Study dashboard', self.open_study_dashboard),
            ('Add study topic', self.add_study_topic),
            ('Sync study dashboard now', lambda:self.study_sync.request(force=True)),
            ('Compact view', self.compact_view),
            ('Full controls', self.full_view),
            ('Add audio file or stream', self.add_audio),
            ('Recording credits', self.recording_credits),
            ('Focus session', lambda: self.choose('focus')),
            ('Short break', lambda: self.choose('break')),
            ('Long break', lambda: self.choose('long_break')),
            ('Focus settings…', self.settings),
            ('Restart Pomodoro cycle', self.restart_cycle),
        ]
        self.build_responsive_layout()
        self.dashboard_button=button('▦',self.open_study_dashboard)
        self.dashboard_button.get_style_context().add_class('menu-button')
        self.dashboard_button.set_tooltip_text('Open the native Study Dashboard app')
        self.panel.get_children()[0].pack_end(self.dashboard_button,False,False,4)
        self.connect('destroy', self.close_audio)
        self.finish()
        self.update()
        self.poll_source = GLib.timeout_add_seconds(1, self.update) if poll else None
        self.connect('destroy', self.stop_poll)

    def stop_poll(self, *_):
        if self.poll_source:
            GLib.source_remove(self.poll_source)
            self.poll_source = None
        if self.layout_source:
            GLib.source_remove(self.layout_source)
            self.layout_source = None

    def place(self, preferred=False):
        super().place(preferred)
        display = self.get_display()
        monitor = display.get_monitor_at_window(self.get_window()) or display.get_primary_monitor() or display.get_monitor(0)
        area = monitor.get_workarea()
        x, y = self.get_position()
        width, height = self.get_size()
        self.move(max(area.x, min(x, area.x + area.width - width)),
                  max(area.y, min(y, area.y + area.height - height)))
        return False

    def close_audio(self, *_):
        self.timer.checkpoint_study()
        self.alerts.close()
        if self.audio_dialog:
            self.audio_dialog.destroy()
        if self.media_controls:
            self.media_controls.close()
        if self.audio:
            self.audio.close()

    def toggle(self):
        self.acknowledge_completion()
        self.timer.toggle()
        self.topic_refresh_at = 0
        self.update()

    def reset(self):
        self.acknowledge_completion()
        self.timer.reset()
        self.update()

    def skip(self):
        self.acknowledge_completion()
        self.timer.skip()
        self.update()

    def restart_cycle(self):
        self.acknowledge_completion()
        self.timer.restart_cycle()
        self.update()

    def choose(self, mode):
        self.acknowledge_completion()
        self.timer.choose(mode)
        self.update()

    def set_minutes(self, minutes):
        self.timer.set_minutes(minutes)
        self.update()

    def topic_row(self):
        row = Gtk.Box(spacing=6)
        picker = Gtk.ComboBoxText()
        picker.set_hexpand(True)
        for renderer in picker.get_cells():
            if isinstance(renderer, Gtk.CellRendererText):
                renderer.set_property('ellipsize', Pango.EllipsizeMode.END)
                renderer.set_property('width-chars', 12)
        picker.set_tooltip_text('Study topic. Changing a running topic splits the recorded time without resetting the timer.')
        picker.connect('changed', self.study_topic_changed)
        self.topic_pickers.append(picker)
        row.pack_start(picker, True, True, 0)
        add = button('+', self.add_study_topic)
        add.set_tooltip_text('Add a study topic')
        row.pack_end(add, False, False, 0)
        return row

    def refresh_study_topics(self, force=False):
        if not force and time.monotonic()-self.topic_refresh_at < 10:
            return
        selected = self.timer.data['topic_id']
        topics = self.timer.study.topics()
        if not any(topic['id'] == selected for topic in topics):
            topic = self.timer.study.topic(selected)
            if topic:
                topics.append(topic)
        self.updating_topics = True
        try:
            for picker in self.topic_pickers:
                picker.remove_all()
                for topic in topics:
                    picker.append(topic['id'], topic['name'])
                picker.set_active_id(selected)
        finally:
            self.updating_topics = False
        self.topic_today = {item['id']:item['seconds'] for item in self.timer.study.snapshot(days=1)['topics']}
        self.topic_refresh_at = time.monotonic()

    def study_topic_changed(self, picker):
        if self.updating_topics or not picker.get_active_id():
            return
        self.timer.select_topic(picker.get_active_id())
        self.refresh_study_topics(force=True)
        self.update()

    def add_study_topic(self):
        from study_dialogs import edit_topic
        identifier = edit_topic(self, self.timer.study)
        if identifier:
            self.timer.select_topic(identifier)
            self.refresh_study_topics(force=True)
            self.update()

    def open_study_dashboard(self):
        self.timer.checkpoint_study()
        from study_runtime import open_dashboard
        open_dashboard()

    def save_sound(self):
        write(self.sound_path, self.sound_prefs)

    def apply_audio_source(self):
        if not self.audio:
            return
        if self.sound_prefs['mode'] == 'generated':
            self.audio.set_sound(self.sound_prefs['sound'])
        elif self.sound_prefs['mode'] == 'online':
            self.audio.set_playlist(self.library.playlist(self.sound_prefs['sound']))
        else:
            self.audio.set_media(self.library.uri(self.sound_prefs['mode'], self.sound_prefs['sound']))

    def next_online_sound(self):
        if self.audio and self.sound_prefs['mode'] == 'online':
            self.audio.next_track()
            self.update_sound()

    def change_source(self, picker):
        mode = picker.get_active_id()
        if not mode or not hasattr(self, 'library'):
            return
        self.sound_prefs['selections'][self.sound_prefs['mode']] = self.sound_prefs['sound']
        self.sound_prefs['mode'] = mode
        self.sound_names = self.library.choices(mode)
        selected = self.sound_prefs['selections'].get(mode, 'rain')
        if selected not in self.sound_names:
            selected = 'rain'
        self.sound_picker.remove_all()
        for key, name in self.sound_names.items():
            self.sound_picker.append(key, name)
        self.sound_picker.set_active_id(selected)

    def add_audio(self):
        if not hasattr(self, 'library'):
            return self.message('Background audio', 'The recording catalog is unavailable. Reinstall the Focus upgrade.')
        if self.audio_dialog:
            self.audio_dialog.present()
            return
        from focus_audio_dialog import AddAudioDialog
        self.audio_dialog = AddAudioDialog(self, self.library, self.audio_added)
        self.audio_dialog.connect('destroy', self.audio_dialog_closed)

    def audio_dialog_closed(self, *_):
        self.audio_dialog = None

    def audio_added(self, item):
        self.source_picker.set_active_id(item['mode'])
        # Refresh even when a sound was added to the currently selected source.
        self.change_source(self.source_picker)
        self.sound_picker.set_active_id(item['id'])

    def recording_credits(self):
        if not hasattr(self, 'library'):
            return
        dialog = Gtk.Dialog(title='Recording credits', transient_for=self, modal=True)
        dialog.get_style_context().add_class('widget-dialog')
        dialog.set_default_size(580, 440)
        dialog.add_button('Close', Gtk.ResponseType.CLOSE)
        view = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        view.set_left_margin(16)
        view.set_right_margin(16)
        view.get_buffer().set_text(self.library.credits())
        scroll = Gtk.ScrolledWindow()
        scroll.add(view)
        dialog.get_content_area().pack_start(scroll, True, True, 0)
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def change_sound(self, picker):
        sound = picker.get_active_id()
        if sound:
            self.sound_prefs['sound'] = sound
            self.audio_error = ''
            try:
                self.apply_audio_source()
            except (ValueError, KeyError, OSError, RuntimeError, GLib.Error) as error:
                self.on_audio_error(str(error))
            self.save_sound()
            self.update_sound()

    def change_volume(self, scale):
        self.sound_prefs['volume'] = scale.get_value() / 100
        if self.audio:
            self.audio.set_volume(self.sound_prefs['volume'])
        self.save_sound()
        self.update_sound()

    def change_focus_only(self, check):
        self.sound_prefs['focus_only'] = check.get_active()
        self.save_sound()
        self.update_sound()

    def toggle_sound(self):
        if self.audio:
            self.media_action('PlayPause')

    def media_action(self, action):
        if not self.audio:
            return
        if action == 'PlayPause':
            action = 'Pause' if self.audio_requested else 'Play'
        if action == 'Play':
            self.audio_error = ''
            self.audio_requested = True
            self.audio_paused = False
        elif action in ('Pause', 'Stop'):
            self.audio_requested = False
            self.audio_paused = action == 'Pause'
            if action == 'Stop':
                self.audio.stop()
        self.update_sound()

    def on_audio_error(self, text):
        self.audio_requested = False
        self.audio_paused = False
        self.audio_error = text
        if hasattr(self, 'sound_status'):
            self.update_sound()

    def update_sound(self):
        name = self.sound_names.get(self.sound_prefs['sound'], 'Background audio')
        allowed = not self.sound_prefs['focus_only'] or (self.timer.running and self.timer.data['mode'] == 'focus')
        playing = self.audio_requested and allowed
        if self.audio:
            self.audio.set_playing(playing)
        self.sound_button.set_label(('Pause' if allowed else 'Stop') if self.audio_requested else 'Play')
        if self.audio_error:
            text = self.audio_error
        elif self.audio_requested and not allowed:
            text = 'Sound ready · waiting for focus'
        elif playing:
            name = self.sound_names[self.sound_prefs['sound']]
            source = {'recorded': 'recording', 'online': 'online', 'generated': 'generated'}[self.sound_prefs['mode']]
            text = ('Connecting… · ' if self.audio and self.audio.loading else '') + f"{name} · {source} · {round(self.sound_prefs['volume'] * 100)}%"
        else:
            text = 'Sound off · ' + ('internet needed to play' if self.sound_prefs['mode'] == 'online' else 'works offline')
        self.sound_status.set_text(text)
        online = self.sound_prefs['mode'] == 'online'
        self.next_sound_button.set_visible(online)
        if online and playing and self.audio and self.audio.current_track:
            track = self.audio.current_track
            self.sound_status.set_text(f"{name} · shuffled online")
            self.sound_status.set_tooltip_text(f"Now playing: {track['name']}\nCreator: {track.get('author', 'Personal source')}\nAvailable recordings are shuffled within this sound type. Use ↻ to skip.")
        else:
            self.sound_status.set_tooltip_text(text)
        self.compact_sound.set_label('Ⅱ' if playing else '♫')
        self.compact_sound.set_tooltip_text('Pause background sound' if playing else 'Play background sound')
        self.compact_status.set_text(self.completion_text or self.sound_status.get_text())
        self.compact_status.set_tooltip_text(self.sound_status.get_tooltip_text())
        if self.media_controls:
            self.media_controls.publish()

    def settings(self):
        dialog = Gtk.Dialog(title='Focus settings', transient_for=self, modal=True)
        dialog.get_style_context().add_class('widget-dialog')
        dialog.set_default_size(360, 320)
        dialog.add_buttons('Cancel', Gtk.ResponseType.CANCEL, 'Apply', Gtk.ResponseType.OK)
        grid = Gtk.Grid(column_spacing=16, row_spacing=14, margin=20)
        spins = []
        for row, (title, key, minimum, maximum) in enumerate([
            ('Focus minutes', 'focus_minutes', 1, 180),
            ('Short break minutes', 'break_minutes', 1, 60),
            ('Long break minutes', 'long_break_minutes', 1, 120),
            ('Focus sessions per cycle', 'long_break_every', 1, 12),
        ]):
            text = Gtk.Label(label=title, xalign=0)
            spin = Gtk.SpinButton.new_with_range(minimum, maximum, 1)
            spin.set_value(self.timer.data[key])
            spins.append(spin)
            grid.attach(text, 0, row, 1, 1)
            grid.attach(spin, 1, row, 1, 1)
        auto_breaks = Gtk.CheckButton(label='Start breaks automatically')
        auto_breaks.set_active(self.timer.data['auto_start_breaks'])
        auto_focus = Gtk.CheckButton(label='Start focus automatically after a break')
        auto_focus.set_active(self.timer.data['auto_start_focus'])
        completion_sound = Gtk.CheckButton(label='Play a soft chime when a session ends')
        completion_sound.set_active(bool(self.sound_prefs['completion_sound']))
        grid.attach(auto_breaks, 0, 4, 2, 1)
        grid.attach(auto_focus, 0, 5, 2, 1)
        grid.attach(completion_sound, 0, 6, 2, 1)
        grid.attach(Gtk.Label(label='Duration changes apply to the next session.\nA paused session keeps its remaining time.', xalign=0), 0, 7, 2, 1)
        dialog.get_content_area().add(grid)
        dialog.show_all()
        while dialog.run() == Gtk.ResponseType.OK:
            try:
                self.timer.configure(*(spin.get_value_as_int() for spin in spins), auto_breaks.get_active(), auto_focus.get_active())
                self.sound_prefs['completion_sound'] = completion_sound.get_active()
                self.save_sound()
                break
            except ValueError as error:
                self.message('Check focus settings', str(error))
        dialog.destroy()
        self.update()

    def update(self):
        requested = self.timer.study.take_requested_topic()
        if requested:
            self.timer.select_topic(requested)
            self.topic_refresh_at = 0
        ended = self.timer.tick()
        pending = self.timer.consume_completion()
        ended = ended or pending
        self.refresh_study_topics()
        self.study_sync.request()
        if ended:
            next_mode = self.timer.data['mode']
            self.completion_text = ('Break time — press Start' if next_mode != 'focus' else 'Break complete — ready to focus') if not self.timer.running else ''
            self.alerts.show(ended, next_mode, self.timer.remaining // 60,
                             running=self.timer.running, sound=bool(self.sound_prefs['completion_sound']))
        remaining = self.timer.remaining
        self.time_label.set_text(f'{remaining // 60:02d}:{remaining % 60:02d}')
        mode = self.timer.data['mode']
        name = self.timer.MODES[mode]
        self.mode_label.set_text(name + (' · running' if self.timer.running else ' · ready'))
        self.toggle_button.set_label('Pause' if self.timer.running else 'Start ' + name.lower())
        self.compact_time.set_text(self.time_label.get_text())
        self.compact_mode.set_text(name + (' · running' if self.timer.running else ' · ready'))
        self.compact_toggle.set_label('Pause' if self.timer.running else 'Start break' if mode != 'focus' else 'Start focus')
        count, every = self.timer.data['completed_in_cycle'], self.timer.data['long_break_every']
        self.cycle.set_text(f'Cycle {count} / {every}' + (' · Long break earned' if mode == 'long_break' else f' · Long break in {max(0, every - count)}'))
        self.today.set_text(f'Today · {self.timer.today_minutes()} min · {self.timer.today_sessions()} sessions')
        self.ring.queue_draw()
        self.update_sound()
        from study_store import duration
        tracked = self.topic_today.get(self.timer.data['topic_id'],0)
        tracking = self.timer.data.get('study_tracking')
        if tracking and tracking.get('boot') == self.timer.boot:
            tracked += min(tracking['cap'],max(0,self.timer.monotonic()-tracking['mono']))
        self.compact_status.set_text(self.completion_text or 'Topic today · '+duration(tracked))
        return True

    def acknowledge_completion(self):
        self.completion_text = ''
        self.timer.consume_completion()
        self.alerts.clear()

    def start_ready_phase(self, expected):
        if self.timer.data['mode'] == expected and not self.timer.running:
            self.toggle()

    def build_responsive_layout(self):
        self.panel.get_style_context().add_class('focus-panel')
        css = Gtk.CssProvider()
        css.load_from_data(b'.focus-panel {padding:12px;} .focus-panel .compact-time {font-size:30px;}')
        Gtk.StyleContext.add_provider_for_screen(self.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        full = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for child in self.panel.get_children()[1:]:
            expand, fill, padding, pack_type = self.panel.query_child_packing(child)
            self.panel.remove(child)
            (full.pack_end if pack_type == Gtk.PackType.END else full.pack_start)(child, expand, fill, padding)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.set_propagate_natural_width(False)
        scroll.set_propagate_natural_height(False)
        scroll.add(full)
        compact = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        clock = Gtk.Box(spacing=10)
        self.compact_time = label('', 'compact-time')
        self.compact_mode = label('', 'muted', True)
        clock.pack_start(self.compact_time, False, False, 0)
        clock.pack_start(self.compact_mode, True, True, 0)
        compact.pack_start(clock, True, True, 0)
        compact.pack_start(self.topic_row(), False, False, 0)
        actions = Gtk.Box(spacing=6)
        self.compact_toggle = button('Start focus', self.toggle, True)
        self.compact_sound = button('♫', self.toggle_sound)
        actions.pack_start(self.compact_toggle, True, True, 0)
        actions.pack_start(button('Skip', self.skip), False, False, 0)
        actions.pack_end(self.compact_sound, False, False, 0)
        compact.pack_start(actions, False, False, 0)
        self.compact_status = label('', 'muted', True)
        compact.pack_start(self.compact_status, False, False, 0)
        self.layout_stack = Gtk.Stack()
        self.layout_stack.set_homogeneous(False)
        self.layout_stack.add_named(scroll, 'full')
        self.layout_stack.add_named(compact, 'compact')
        self.panel.pack_start(self.layout_stack, True, True, 0)
        self.compact_layout = None
        self.layout_source = None
        self.connect('size-allocate', self.adapt_layout)
        for handle in self.handles.values():
            handle.set_tooltip_text('Drag to resize; shrink to switch to compact controls')
        self.handles['se'].set_size_request(22, 22)

    def adapt_layout(self, _widget, allocation):
        compact = allocation.height < 440 or allocation.width < 315
        if compact != self.compact_layout:
            self.compact_layout = compact
            if self.layout_source is None:
                # Changing a measured child inside size-allocate discards its resize request.
                self.layout_source = GLib.idle_add(self.apply_layout)

    def apply_layout(self):
        self.layout_source = None
        self.layout_stack.set_visible_child_name('compact' if self.compact_layout else 'full')
        self.layout_stack.queue_resize()
        return False

    def compact_view(self):
        self.resize(270, 250)

    def full_view(self):
        self.resize(350, 540)

    def draw_ring(self, area, cr):
        width, height = area.get_allocated_width(), area.get_allocated_height()
        cx, cy = width / 2, height / 2
        radius = max(1, min(width, height) / 2 - 6)
        cr.set_line_width(5)
        cr.set_source_rgb(.14, .16, .21)
        cr.arc(cx, cy, radius, 0, 2 * math.pi)
        cr.stroke()
        fraction = max(0, min(1, self.timer.remaining / self.timer.duration))
        colors = {'focus': (.718, .710, 1), 'break': (.43, .82, .67), 'long_break': (.40, .72, 1)}
        cr.set_source_rgb(*colors[self.timer.data['mode']])
        cr.arc(cx, cy, radius, -math.pi / 2, -math.pi / 2 + 2 * math.pi * fraction)
        cr.stroke()
        return False


WIDGETS={'health':HealthWidget,'focus':FocusWidget}
if __name__=='__main__':
    kind=sys.argv[1] if len(sys.argv)>1 else 'health'
    if kind not in WIDGETS:raise SystemExit('Choose health or focus')
    runtime=Path(os.environ.get('XDG_RUNTIME_DIR','/tmp'));lock=(runtime/('laptop-widget-'+kind+'.lock')).open('a+')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:raise SystemExit(0)
    widget=WIDGETS[kind]();Gtk.main()
