#!/usr/bin/env python3
"""On-demand native GTK study dashboard. Closing it does not stop the timer."""
from datetime import datetime, timedelta
from pathlib import Path
import csv
import math
import subprocess
import time
import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gio, GLib
from storage import CONFIG, STATE, read, write
from study_store import StudyStore, UNASSIGNED, ZONE, duration
from study_dialogs import edit_topic
from study_runtime import SyncScheduler, start_timer

CSS = b'''
.study-window {background:#10141d;color:#e9edf6;}
.study-window label {color:#e9edf6;}
.study-window .muted {color:#a9b6cc;font-size:11px;}
.study-window .metric {font-size:26px;font-weight:600;}
.study-window .card {background:#1b2230;border-radius:12px;padding:12px;}
.study-window treeview {background:#161c27;color:#e9edf6;}
.study-window treeview:selected {background:#3e4d78;}
.study-window entry {background:#1b2230;color:#e9edf6;}
.study-window button {background-image:none;background:#263047;color:#e9edf6;text-shadow:none;border-radius:7px;}
.study-window headerbar {background:#1b2230;color:#e9edf6;}
'''


class StudyDashboard(Gtk.Window):
    def __init__(self, store=None, poll=True, sync_enabled=True):
        super().__init__(title='Study dashboard')
        self.store = store or StudyStore(STATE/'focus-study.sqlite3')
        if store is None:
            self.store.import_legacy(read(STATE/'focus.json').get('sessions', []))
        self.scheduler = SyncScheduler(enabled=sync_enabled)
        self.set_default_size(940, 700)
        self.set_size_request(600, 450)
        self.get_style_context().add_class('study-window')
        provider = Gtk.CssProvider();provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(self.get_screen(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        header = Gtk.HeaderBar(title='Study dashboard', subtitle='Actual focus time, organized by topic')
        header.set_show_close_button(True)
        self.set_titlebar(header)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=18)
        self.add(outer)
        toolbar = Gtk.Box(spacing=8)
        self.period = Gtk.ComboBoxText()
        for key, name in [('1','Today'),('7','Last 7 days'),('30','Last 30 days'),('all','All time')]:self.period.append(key,name)
        self.period.set_active_id('7')
        self.period.connect('changed',lambda *_:self.refresh())
        self.search = Gtk.SearchEntry(placeholder_text='Search topics')
        self.search.set_hexpand(True);self.search.connect('search-changed',lambda *_:self.fill_topics())
        toolbar.pack_start(self.period,False,False,0);toolbar.pack_start(self.search,True,True,0)
        for text, callback in [('New topic',self.add_topic),('Edit',self.edit_selected),('Use in timer',self.use_selected)]:
            action=Gtk.Button(label=text);action.connect('clicked',lambda _,fn=callback:fn());toolbar.pack_end(action,False,False,0)
        outer.pack_start(toolbar,False,False,0)
        cards=Gtk.Box(spacing=12);self.metrics=[]
        for title in ['Focus time in this period','Completed Pomodoros','Topics studied']:
            card=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=4);card.get_style_context().add_class('card')
            caption=Gtk.Label(label=title,xalign=0);caption.get_style_context().add_class('muted')
            value=Gtk.Label(label='—',xalign=0);value.get_style_context().add_class('metric')
            card.pack_start(caption,False,False,0);card.pack_start(value,False,False,0);cards.pack_start(card,True,True,0)
            self.metrics.append(value)
        outer.pack_start(cards,False,False,0)
        self.chart=Gtk.DrawingArea();self.chart.set_size_request(-1,125);self.chart.connect('draw',self.draw_chart)
        outer.pack_start(self.chart,False,False,0)
        self.pages=Gtk.Notebook();outer.pack_start(self.pages,True,True,0)
        self.topic_rows=Gtk.ListStore(str,str,str,str,str,int,str,str)
        self.topic_view=Gtk.TreeView(model=self.topic_rows);self.topic_view.set_headers_visible(True)
        for number, title in enumerate(['Topic','Status','Period time','All-time time','Time goal']):
            cell=Gtk.CellRendererText();column=Gtk.TreeViewColumn(title,cell,text=number)
            column.set_resizable(True);column.set_expand(number==0);self.topic_view.append_column(column)
        progress=Gtk.CellRendererProgress();self.topic_view.append_column(Gtk.TreeViewColumn('Goal progress',progress,value=5,text=6))
        self.topic_view.get_selection().connect('changed',lambda *_:None)
        self._page(self.topic_view,'Topics')
        self.activity_rows=Gtk.ListStore(str,str,str,str)
        self.activity_view=Gtk.TreeView(model=self.activity_rows)
        for number,title in enumerate(['Started','Topic','Actual focus time','Activity']):
            column=Gtk.TreeViewColumn(title,Gtk.CellRendererText(),text=number);column.set_resizable(True)
            column.set_expand(number==1);self.activity_view.append_column(column)
        self._page(self.activity_view,'Recent activity')
        bottom=Gtk.Box(spacing=8)
        self.sync_status=Gtk.Label(xalign=0);self.sync_status.set_hexpand(True);self.sync_status.set_ellipsize(3)
        self.sync_status.get_style_context().add_class('muted');bottom.pack_start(self.sync_status,True,True,0)
        for title,callback in [('Export CSV',self.export_csv),('Sync now',self.sync_now),('Android setup',self.phone_setup)]:
            action=Gtk.Button(label=title);action.connect('clicked',lambda _,fn=callback:fn());bottom.pack_end(action,False,False,0)
        outer.pack_start(bottom,False,False,0)
        self.cloud_enabled=Gtk.CheckButton(label='Keep my private phone dashboard updated in Google Drive')
        self.cloud_enabled.set_active(bool(read(CONFIG/'study-sync.json').get('enabled')))
        self.cloud_enabled.connect('toggled',self.change_sync)
        outer.pack_start(self.cloud_enabled,False,False,0)
        note=Gtk.Label(label='Time goals measure effort, not mastery. Historical sessions without a topic remain Unassigned. Cloud is a viewing mirror; edit topics on this PC.',xalign=0)
        note.set_line_wrap(True);note.get_style_context().add_class('muted');outer.pack_start(note,False,False,0)
        self.data={};self.refresh();self.show_all()
        self.refresh_source=GLib.timeout_add_seconds(10,self.refresh) if poll else None
        self.connect('destroy',self.close)

    def _page(self,child,title):
        scroll=Gtk.ScrolledWindow();scroll.set_policy(Gtk.PolicyType.AUTOMATIC,Gtk.PolicyType.AUTOMATIC)
        scroll.add(child);self.pages.append_page(scroll,Gtk.Label(label=title))

    def refresh(self):
        days=self.period.get_active_id()
        self.data=self.store.snapshot(None if days=='all' else int(days))
        self.metrics[0].set_text(duration(self.data['total_seconds']))
        self.metrics[1].set_text(str(self.data['completed_sessions']))
        self.metrics[2].set_text(str(sum(topic['seconds']>0 for topic in self.data['topics'])))
        self.fill_topics();self.activity_rows.clear()
        names={topic['id']:topic['name'] for topic in self.data['topics']}
        for item in self.data['intervals'][:500]:
            self.activity_rows.append([datetime.fromtimestamp(item['started'],ZONE).strftime('%b %d, %I:%M %p'),
                names.get(item['topic_id'],'Unassigned'),duration(item['seconds']),
                'Historical completed session' if item['legacy'] else item['reason'].capitalize()])
        status=read(STATE/'study-sync-status.json')
        if status.get('running'):text='Syncing private study dashboard…'
        elif status.get('error'):text='Saved locally · '+status['error']
        elif status.get('synced_at'):
            age=max(0,int((time.time()-status['synced_at'])/60));text=f'Phone dashboard updated {age}m ago · automatic sync every 5m'
        else:text='Stored locally · Google sync has not completed yet'
        self.sync_status.set_text(text);self.sync_status.set_tooltip_text(text)
        self.chart.queue_draw();return True

    def fill_topics(self):
        if not hasattr(self,'data'):return
        selected=self.selected_id();query=self.search.get_text().casefold();self.topic_rows.clear()
        for topic in self.data.get('topics',[]):
            if query not in (topic['name']+' '+topic['notes']).casefold():continue
            progress=topic['progress'];goal=topic['goal_minutes']*60
            row=self.topic_rows.append([topic['name'],topic['status'].capitalize(),duration(topic['seconds']),
                duration(topic['all_seconds']),duration(goal) if goal else 'No time goal',
                round(progress*100) if progress is not None else 0,
                f'{progress:.0%}' if progress is not None else '—',topic['id']])
            if topic['id']==selected:self.topic_view.get_selection().select_iter(row)

    def selected_id(self):
        if not hasattr(self,'topic_view'):return None
        model,iterator=self.topic_view.get_selection().get_selected()
        return model[iterator][7] if iterator else None

    def message(self,title,text):
        dialog=Gtk.MessageDialog(transient_for=self,modal=True,buttons=Gtk.ButtonsType.CLOSE,text=title)
        dialog.format_secondary_text(text);dialog.run();dialog.destroy()

    def add_topic(self):
        if edit_topic(self,self.store):self.refresh()

    def edit_selected(self):
        identifier=self.selected_id()
        if not identifier:return self.message('Choose a topic','Select a topic row first.')
        if identifier==UNASSIGNED:return self.message('Historical study','Unassigned preserves study that has no recorded topic. Create a new topic to categorize future focus time.')
        if edit_topic(self,self.store,self.store.topic(identifier)):self.refresh()

    def use_selected(self):
        identifier=self.selected_id()
        if not identifier:return self.message('Choose a topic','Select a topic row first.')
        self.store.request_topic(identifier)
        try:start_timer()
        except (OSError,subprocess.SubprocessError):return self.message('Topic saved','The timer could not be opened. Open Focus Timer Widget from the application menu.')
        self.sync_status.set_text('Topic sent to your timer. A running session continues without resetting.')

    def sync_now(self):
        self.scheduler.request(force=True);self.refresh()

    def open_cloud(self):
        url=read(CONFIG/'study-sync.json').get('url')
        if url:Gio.AppInfo.launch_default_for_uri(url,None)
        else:self.message('Google Sheet','Press Sync now to create your private dashboard. Local tracking works offline.')

    def phone_setup(self):
        self.message('Android companion','Install the Focus Study Android app on your phone.\n\nTap Connect Google Drive, then select Focus Study Snapshot.json in the system file picker. Your phone’s Drive app handles sign-in.\n\nThe PC updates that private file every five minutes while the timer runs. Refresh in the phone app loads the latest copy available from Drive; the last snapshot date is always shown.\n\nEdit topics on this PC. The phone keeps an offline viewing copy and contains no PC account credentials.')

    def change_sync(self,check):
        config=read(CONFIG/'study-sync.json');config['enabled']=check.get_active();write(CONFIG/'study-sync.json',config)
        if check.get_active():self.scheduler.request(force=True)
        self.refresh()

    def export_csv(self):
        dialog=Gtk.FileChooserDialog(title='Export study activity',transient_for=self,action=Gtk.FileChooserAction.SAVE)
        dialog.add_buttons('Cancel',Gtk.ResponseType.CANCEL,'Export',Gtk.ResponseType.OK)
        dialog.set_current_name('study-activity.csv');dialog.set_do_overwrite_confirmation(True)
        if dialog.run()==Gtk.ResponseType.OK:
            try:
                with open(dialog.get_filename(),'w',newline='',encoding='utf-8') as output:
                    writer=csv.writer(output);writer.writerow(['Topic','Started','Ended','Actual seconds','Activity','Historical'])
                    names={topic['id']:topic['name'] for topic in self.data['topics']}
                    for row in self.data['intervals']:
                        name=names.get(row['topic_id'],'Unassigned')
                        if name.startswith(('=','+','-','@')):name="'"+name
                        writer.writerow([name,datetime.fromtimestamp(row['started'],ZONE).isoformat(),
                            datetime.fromtimestamp(row['ended'],ZONE).isoformat(),round(row['seconds'],3),row['reason'],bool(row['legacy'])])
            except OSError as error:self.message('Export unavailable',str(error))
        dialog.destroy()

    def draw_chart(self,area,cr):
        width,height=area.get_allocated_width(),area.get_allocated_height();cr.set_source_rgb(.10,.13,.19);cr.paint()
        if not self.data:return False
        count=min(30,self.data['days'] or 14);today=datetime.fromtimestamp(self.data['generated'],ZONE).date()
        days=[today-timedelta(days=index) for index in reversed(range(count))]
        values=[self.data['daily'].get(str(day),0)/60 for day in days];maximum=max([1,*values])
        cr.select_font_face('DejaVu Sans');cr.set_font_size(10);cr.set_source_rgb(.7,.76,.86)
        cr.move_to(12,16);cr.show_text(f'Daily focus · {count} days · minutes')
        slot=max(1,(width-28)/count)
        for index,(day,value) in enumerate(zip(days,values)):
            x=14+index*slot;bar_height=(height-53)*value/maximum
            cr.set_source_rgb(.64,.62,1);cr.rectangle(x,height-23-bar_height,max(2,slot-5),bar_height);cr.fill()
            if index%max(1,math.ceil(count/10))==0:
                cr.set_source_rgb(.7,.76,.86);cr.move_to(x,height-7);cr.show_text(day.strftime('%m/%d'))
        return False

    def close(self,*_):
        if self.refresh_source:GLib.source_remove(self.refresh_source);self.refresh_source=None


def main():
    application=Gtk.Application(application_id='dev.saad.FocusStudy',flags=Gio.ApplicationFlags.FLAGS_NONE)
    window=[]
    def activate(app):
        if not window or not window[0].get_visible():
            dashboard=StudyDashboard();dashboard.set_application(app);window[:]=[dashboard]
        window[0].present()
    application.connect('activate',activate)
    application.run(None)


if __name__=='__main__':main()
