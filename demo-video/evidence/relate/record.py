"""Capture actual shell I/O and timing to asciicast v2. Run in this directory."""
import os, pty, fcntl, termios, struct, select, time, json, pathlib
command = pathlib.Path('command.sh').read_text().strip()
pid, fd = pty.fork()
if not pid:
    fcntl.ioctl(1, termios.TIOCSWINSZ, struct.pack('HHHH', 19, 86, 0, 0))
    os.execve('/bin/sh', ['/bin/sh', '--noediting', '-i'], {
        'PATH':os.environ['PATH'], 'PS1':'$ ', 'PS2':'> ', 'TERM':'dumb',
        'LC_ALL':'en_US.UTF-8', 'HISTFILE':'/dev/null', 'NO_COLOR':'1'})
with open(os.environ.get("CAST","query.cast"),'w') as f:
    print(json.dumps(dict(version=2,width=86,height=19,timestamp=int(time.time()),title='Crossroads / Relate')),file=f)
    start = time.monotonic()
    transcript = bytearray()
    def read(seconds):
        end = time.monotonic()+seconds
        while time.monotonic()<end and select.select([fd],[],[],max(0,end-time.monotonic()))[0]:
            try: data=os.read(fd,65536)
            except OSError: break
            if not data: break
            transcript.extend(data)
            print(json.dumps([round(time.monotonic()-start,6),'o',data.decode('utf8')]),file=f)
    read(.25)
    for line in command.splitlines():
        os.write(fd,line.encode()+b'\n')
        read(.5)
    read(4)
    print(transcript.decode(),flush=True); f.flush()
    os.write(fd,b'exit\n')
    read(.5)
    os.close(fd)
    assert os.waitpid(pid,0)[1]==0
