"""Shared dark desktop frame: free/Shift resizing and exact saved positions."""
from pathlib import Path
import signal
from panel_appearance import bind
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk,Gdk,GLib,Pango
from storage import CONFIG,read,write

CSS=b'''
window.widget-frame {background-color:transparent;}
.widget-panel {background-color:rgba(19,22,30,0.92);border:1px solid rgba(255,255,255,0.16);border-radius:22px;padding:18px;}
.widget-panel label {color:#eef0f8;font-family:DejaVu Sans;font-size:12px;}
.widget-panel .heading {font-size:13px;font-weight:600;}
.widget-panel .muted {color:#b2bccf;font-size:11px;}
.widget-panel .large {font-size:34px;font-weight:400;}
.widget-panel button {background-color:#232936;background-image:none;border:1px solid #343c4d;border-radius:9px;box-shadow:none;color:#eef0f8;text-shadow:none;padding:6px 10px;min-height:20px;}
.widget-panel button:hover {background-color:#333b4d;}
.widget-panel button label {font-size:11px;}
.widget-panel button.primary {background-color:#b7b5ff;border-color:#b7b5ff;}
.widget-panel button.primary label {color:#1b1936;}
.widget-panel .menu-button {background:transparent;border:0;padding:0 4px;min-width:14px;}
.widget-panel progressbar trough {background-color:#282e3c;min-height:5px;border:0;border-radius:3px;}
.widget-panel progressbar progress {background-color:#b7b5ff;min-height:5px;border:0;border-radius:3px;}
menu.widget-menu,dialog.widget-dialog {background-color:#191d27;color:#eef0f8;}
menu.widget-menu menuitem {background:transparent;color:#eef0f8;padding:8px 13px;}
menu.widget-menu menuitem label,dialog.widget-dialog label {color:#eef0f8;}
menu.widget-menu menuitem:hover {background-color:#344462;}
menu.widget-menu separator {background-color:#343c4d;}
dialog.widget-dialog button {background-image:none;background-color:#283142;color:#eef0f8;text-shadow:none;}
dialog.widget-dialog textview text {background-color:#191d27;color:#eef0f8;}
.widget-panel viewport,.widget-panel scrolledwindow {background-color:transparent;}
.widget-panel button.task-edit {background:transparent;border:0;padding:4px 2px;}
.widget-panel button.task-edit:hover {background-color:rgba(255,255,255,0.08);}
.widget-panel button.task-edit label {font-size:12px;}
.widget-panel button.task-edit label.muted {font-size:11px;}
.widget-panel checkbutton check {background-color:#232936;border:1px solid #929bb0;}
.widget-panel checkbutton check:checked {background-color:#b7b5ff;color:#1b1936;}
dialog.widget-dialog entry {background-color:#232936;color:#eef0f8;caret-color:#eef0f8;}
dialog.widget-dialog label.muted {color:#b2bccf;font-size:11px;}
tooltip {background-color:#191f2b;color:#edf0f7;border:1px solid #52617b;border-radius:6px;}
tooltip label {color:#edf0f7;}
'''

def label(text='',style=None,expand=False):
    l=Gtk.Label(label=text,xalign=0);l.set_ellipsize(Pango.EllipsizeMode.END)
    if style:l.get_style_context().add_class(style)
    if expand:l.set_hexpand(True)
    return l

def button(text,callback,primary=False):
    b=Gtk.Button(label=text);b.set_focus_on_click(False);b.connect('clicked',lambda _:callback())
    if primary:b.get_style_context().add_class('primary')
    return b

def open_path(path):
    from gi.repository import Gio
    Gio.AppInfo.launch_default_for_uri(Path(path).absolute().as_uri(),None)

class DesktopFrame(Gtk.Window):
    def __init__(self,kind,title,size,minimum,offset):
        super().__init__(title=title)
        self.kind=kind;self.position=CONFIG/(kind+'-position.json');self.resize_drag=None;self.drag=None;self.save_source=None;self.menu_items=[]
        self.set_decorated(False);self.set_resizable(True);self.set_type_hint(Gdk.WindowTypeHint.DESKTOP)
        self.set_keep_below(True);self.set_skip_taskbar_hint(True);self.set_skip_pager_hint(True);self.set_accept_focus(False)
        self.set_app_paintable(True);self.set_focus_on_map(False);self.get_style_context().add_class('widget-frame')
        visual=self.get_screen().get_rgba_visual()
        if visual:self.set_visual(visual)
        self.connect('draw',self.clear);self.connect('destroy',Gtk.main_quit)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT,signal.SIGTERM,self.stop_cleanly)
        css=Gtk.CssProvider();css.load_from_data(CSS);Gtk.StyleContext.add_provider_for_screen(self.get_screen(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION);bind(self,css,CSS)
        self.set_size_request(*minimum);saved=read(self.position)
        self.set_default_size(max(minimum[0],saved.get('width',size[0])),max(minimum[1],saved.get('height',size[1])))
        self.offset=offset
        self.panel=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=14);self.panel.get_style_context().add_class('widget-panel')
        overlay=Gtk.Overlay();overlay.add(self.panel);self.add(overlay);self.add_handles(overlay)
        head=Gtk.Box(spacing=8);grip=Gtk.EventBox();grip.set_visible_window(False);grip.add(label(title,'heading'))
        grip.add_events(Gdk.EventMask.BUTTON_PRESS_MASK|Gdk.EventMask.BUTTON_RELEASE_MASK|Gdk.EventMask.POINTER_MOTION_MASK)
        grip.connect('button-press-event',self.drag_start);grip.connect('motion-notify-event',self.drag_move);grip.connect('button-release-event',self.drag_end)
        head.pack_start(grip,True,True,0)
        menu=button('⋮',self.menu);menu.get_style_context().add_class('menu-button');menu.set_tooltip_text('Widget menu');head.pack_end(menu,False,False,0)
        self.panel.pack_start(head,False,False,0)
        self.connect('configure-event',lambda *_:self.defer_save())
    def finish(self):self.show_all();GLib.idle_add(self.place)
    def clear(self,_widget,cr):
        import cairo
        cr.set_operator(cairo.OPERATOR_SOURCE);cr.set_source_rgba(0,0,0,0);cr.paint();cr.set_operator(cairo.OPERATOR_OVER);return False
    def place(self,preferred=False):
        saved=read(self.position);pos=saved.get('preferred_position',{}) if preferred else saved
        d=self.get_display();monitor=d.get_primary_monitor() or d.get_monitor(0);r=monitor.get_geometry()
        ox,oy=self.offset;x,y=int(pos.get('x',r.x+round(r.width*ox))),int(pos.get('y',r.y+round(r.height*oy)));width,height=self.get_size()
        screens=[d.get_monitor(i).get_geometry() for i in range(d.get_n_monitors())]
        if not any(x<s.x+s.width and x+width>s.x and y<s.y+s.height and y+height>s.y for s in screens):x,y=r.x+24,r.y+80
        self.move(x,y);return False
    def save(self,preferred=False):
        x,y=self.get_position();w,h=self.get_size();p=read(self.position);p.update(x=x,y=y,width=w,height=h)
        if preferred:p['preferred_position']={'x':x,'y':y}
        write(self.position,p);self.save_source=None;return False
    def defer_save(self):
        if self.save_source:GLib.source_remove(self.save_source)
        self.save_source=GLib.timeout_add(400,self.save);return False
    def menu(self):
        menu=Gtk.Menu();menu.get_style_context().add_class('widget-menu')
        for text,callback in self.menu_items+[('Set position',lambda:self.save(True)),('Reset position',lambda:self.place(True)),('Quit widget',self.quit)]:
            item=Gtk.MenuItem(label=text);item.connect('activate',lambda _,cb=callback:cb());menu.append(item)
        menu.show_all();menu.popup_at_pointer(None)
    def stop_cleanly(self):
        editor=getattr(self,'editor',None)
        if editor is not None:
            if not editor.saving:editor.save_draft()
            editor.destroy()
        self.quit();return False
    def quit(self):self.save();self.destroy()
    def drag_start(self,_w,event):
        if event.button==1:self.drag=(event.x_root,event.y_root,self.get_position())
        return True
    def drag_move(self,_w,event):
        if self.drag:
            x,y,(ox,oy)=self.drag;self.move(round(ox+event.x_root-x),round(oy+event.y_root-y))
        return True
    def drag_end(self,*_):self.drag=None;self.defer_save();return True
    def add_handles(self,overlay):
        self.handles={}
        for edge in ('n','s','w','e','nw','ne','sw','se'):
            h=Gtk.EventBox();h.set_visible_window(False);h.set_above_child(True)
            h.set_halign(Gtk.Align.START if 'w' in edge else Gtk.Align.END if 'e' in edge else Gtk.Align.FILL)
            h.set_valign(Gtk.Align.START if 'n' in edge else Gtk.Align.END if 's' in edge else Gtk.Align.FILL)
            h.set_size_request(16 if len(edge)==2 else 8 if edge in ('w','e') else -1,16 if len(edge)==2 else 8 if edge in ('n','s') else -1)
            h.add_events(Gdk.EventMask.BUTTON_PRESS_MASK|Gdk.EventMask.BUTTON_RELEASE_MASK|Gdk.EventMask.POINTER_MOTION_MASK|Gdk.EventMask.ENTER_NOTIFY_MASK|Gdk.EventMask.LEAVE_NOTIFY_MASK)
            h.connect('button-press-event',self.resize_start,edge);h.connect('motion-notify-event',self.resize_move);h.connect('button-release-event',self.resize_end)
            h.connect('enter-notify-event',self.cursor,edge);h.connect('leave-notify-event',self.cursor,None)
            if edge=='se':
                grip=Gtk.DrawingArea();grip.set_size_request(16,16);grip.connect('draw',self.grip);h.add(grip);h.set_tooltip_text('Drag to resize · hold Shift to keep proportions')
            overlay.add_overlay(h);self.handles[edge]=h
    def grip(self,_area,cr):
        cr.set_source_rgba(.65,.72,.83,.7);cr.set_line_width(1)
        for offset in (5,9):cr.move_to(14-offset,14);cr.line_to(14,14-offset)
        cr.stroke();return False
    def cursor(self,_w,_event,edge):
        if not self.resize_drag:self.get_window().set_cursor(Gdk.Cursor.new_from_name(self.get_display(),edge+'-resize') if edge else None)
        return False
    def resize_start(self,handle,event,edge):
        if event.button!=1:return False
        self.resize_drag=(edge,event.x_root,event.y_root,(*self.get_position(),*self.get_size()));handle.grab_add();return True
    def resize_move(self,_handle,event):
        if not self.resize_drag:return False
        edge,rx,ry,(x,y,w,h)=self.resize_drag;dx,dy=round(event.x_root-rx),round(event.y_root-ry);minimum,_=self.get_preferred_size();right,bottom=x+w,y+h
        if len(edge)==2 and event.state&Gdk.ModifierType.SHIFT_MASK:
            tw=w+(-dx if 'w' in edge else dx);th=h+(-dy if 'n' in edge else dy)
            scale=max((w*tw+h*th)/(w*w+h*h),minimum.width/w,minimum.height/h);w,h=round(w*scale),round(h*scale)
            if 'w' in edge:x=right-w
            if 'n' in edge:y=bottom-h
        else:
            if 'w' in edge:x=min(x+dx,right-minimum.width);w=right-x
            elif 'e' in edge:w=max(minimum.width,w+dx)
            if 'n' in edge:y=min(y+dy,bottom-minimum.height);h=bottom-y
            elif 's' in edge:h=max(minimum.height,h+dy)
        self.move(x,y);self.resize(w,h);return True
    def resize_end(self,handle,event):
        if event.button!=1 or not self.resize_drag:return False
        self.resize_move(handle,event);handle.grab_remove();self.resize_drag=None;self.get_window().set_cursor(None);self.defer_save();return True

    def message(self,title,text):
        dialog=Gtk.MessageDialog(transient_for=self,modal=True,message_type=Gtk.MessageType.INFO,buttons=Gtk.ButtonsType.CLOSE,text=title)
        dialog.get_style_context().add_class('widget-dialog');dialog.format_secondary_text(text);dialog.run();dialog.destroy()
