import pty,os,select,signal,time,fcntl,termios,struct,json,sys,pyte,datetime
w,h=73,28
prompt='$research-transfer Can flashcard scheduling help time standing reminders? Compare with fixed timing at the same prompt budget.'
pid,fd=pty.fork()
if not pid:
 os.environ.update(TERM='xterm-256color',COLORTERM='truecolor',LANG='en_US.UTF-8')
 fcntl.ioctl(0,termios.TIOCSWINSZ,struct.pack('HHHH',h,w,0,0))
 os.chdir('../../..')
 os.execvp('codex',['codex','--no-daemon','-c','developer_instructions="English short answer only. This is a read-only demo. Use research-transfer skill with only cross-disciplinary 0.3.2 release in data-packs, SOCIAL-0001 and BIOMED-0011. No writes, no external sources or network, no changes or subagents. If direct retrieval unavailable, acknowledge limits. Keep answer under 65 words and label as proposed only."','--no-alt-screen','-s','read-only','-a','never'])
s=pyte.Screen(w,h)
stream=pyte.ByteStream(s)
def send(x): os.write(fd,x.encode())
s.write_process_input=send
frames=[]
def collect(duration):
 end=time.monotonic()+duration
 while time.monotonic()<end:
  if select.select([fd],[],[],0.01)[0]:
   chunk=os.read(fd,100000)
   if not chunk: raise EOFError
   stream.feed(chunk)
   if b'\x1b]11;?' in chunk: send('\x1b]11;rgb:1010/1212/1313\x1b\\')
   if b'\x1b]10;?' in chunk: send('\x1b]10;rgb:ffff/ffff/ffff\x1b\\')
   if b'\x1b[c' in chunk: send('\x1b[?1;2c')
   if b'\x1b[?u' in chunk: send('\x1b[?0u')
   frames.append([round(time.monotonic()-start,3),s.display,s.cursor.x,s.cursor.y,s.cursor.hidden])
def show(): print('\n'.join(f'{i} {r.rstrip()}' for i,r in enumerate(s.display) if r.strip()),flush=True)
start=time.monotonic()
print(datetime.datetime.now(datetime.timezone.utc).isoformat(),flush=True)
try:
 collect(5);show()
 if 'ready' in sys.argv:
  for i in range(0,len(prompt),3):send(prompt[i:i+3]);collect(.081)
  collect(2);show()
  if 'submit' in sys.argv and 'prompt budget' in ' '.join(s.display):
   send('\r');collect(4);show()
   for i in range(10):collect(5);show()
finally:
 os.kill(pid,signal.SIGTERM)
 with open('.private.json','w') as f: json.dump(frames,f)
