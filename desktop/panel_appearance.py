"""Live background-only opacity for native widgets; Music is intentionally excluded."""
import json
from pathlib import Path
from gi.repository import GLib
PATH=Path.home()/'.config/desktop-controls/appearance.json'

def styled(css,path=PATH):
    try:opacity=max(40,min(100,int(json.loads(Path(path).read_text()).get('opacity',92))))/100
    except (OSError,ValueError,TypeError):opacity=.92
    return css.replace(b'rgba(19,22,30,0.92)',('rgba(19,22,30,'+str(opacity)+')').encode())

def bind(window,provider,css):
    state={'mtime':object(),'source':None}
    def update():
        try:mtime=PATH.stat().st_mtime_ns
        except OSError:mtime=None
        if state['mtime']!=mtime:provider.load_from_data(styled(css));state['mtime']=mtime
        return True
    def close(*_):
        if state['source']:GLib.source_remove(state['source']);state['source']=None
    update();state['source']=GLib.timeout_add_seconds(2,update);window.connect('destroy',close)
