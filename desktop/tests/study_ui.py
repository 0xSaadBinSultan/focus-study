"""Exercise study controls and dashboard against private synthetic data in Xvfb."""
from pathlib import Path
import tempfile
import time
import sys
from unittest.mock import patch
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk,Gdk,GLib
import desktop
import widgets
import study_dashboard
from models import FocusTimer
from study_store import StudyStore


def pump(seconds=.12):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        while Gtk.events_pending():Gtk.main_iteration_do(False)
        time.sleep(.005)


def capture(window,path):
    geometry=window.get_window().get_geometry();width,height=geometry.width,geometry.height;x,y=window.get_position()
    image=Gdk.pixbuf_get_from_window(Gdk.get_default_root_window(),x,y,width,height)
    assert image is not None
    image.savev(str(path),'png',[],[])


def fill_dialog(name):
    for window in Gtk.Window.list_toplevels():
        if isinstance(window,Gtk.Dialog) and 'study topic' in window.get_title():
            def visit(widget):
                if isinstance(widget,Gtk.Entry) and not isinstance(widget,Gtk.SpinButton):widget.set_text(name)
                if isinstance(widget,Gtk.SpinButton):widget.set_value(2)
                if isinstance(widget,Gtk.Container):
                    for child in widget.get_children():visit(child)
            visit(window);window.response(Gtk.ResponseType.OK)
    return False


def main():
    output=Path(sys.argv[1]).resolve();output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory);wall=[time.time()];mono=[1000.0]
        timer=FocusTimer(root/'focus.json',clock=lambda:wall[0],monotonic=lambda:mono[0])
        graph=timer.study.save_topic('Graph algorithms',120)
        with patch.object(desktop,'CONFIG',root),patch.object(widgets,'CONFIG',root),patch.object(study_dashboard,'CONFIG',root),patch.object(Gtk,'main_quit',lambda *_:None):
            widget=widgets.FocusWidget(poll=False,timer=timer,audio_sink='fakesink sync=true',sync_enabled=False)
            widget.compact_view();pump(.2)
            widget.topic_pickers[-1].set_active_id(graph);widget.toggle()
            wall[0]+=180;mono[0]+=180;widget.toggle()
            assert timer.study.snapshot()['total_seconds']==180
            assert '3m' in widget.compact_status.get_text()
            GLib.idle_add(fill_dialog,'Probability');widget.add_study_topic();pump(.1)
            probability=timer.data['topic_id'];assert timer.study.topic(probability)['name']=='Probability'
            assert all(picker.get_active_id()==probability for picker in widget.topic_pickers)
            assert widget.topic_pickers[-1].get_allocated_height()>1
            capture(widget,output/'focus-study-timer.png')
            dashboard=study_dashboard.StudyDashboard(store=timer.study,poll=False,sync_enabled=False)
            pump(.2)
            assert len(dashboard.topic_rows)==3
            assert dashboard.metrics[0].get_text().startswith('3m')
            dashboard.search.set_text('Probability');pump(.35)
            assert len(dashboard.topic_rows)==1
            dashboard.topic_view.get_selection().select_path(Gtk.TreePath.new_from_indices([0]))
            called=[]
            with patch.object(study_dashboard,'start_timer',lambda:called.append(True)):dashboard.use_selected()
            assert called and timer.study.take_requested_topic()==probability
            dashboard.search.set_text('');pump(.3)
            GLib.idle_add(fill_dialog,'Operating systems');dashboard.add_topic();pump(.1)
            assert len(dashboard.topic_rows)==4
            capture(dashboard,output/'focus-study-dashboard.png')
            dashboard.destroy();widget.destroy();pump(.1)
    print('Study GTK checks passed: compact topic picker, topic creation, actual time, dashboard totals/search, and topic handoff without resetting the timer.')


if __name__=='__main__':main()
