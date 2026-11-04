"""Optional runtime acceptance guard: deny non-loopback Python socket connections."""
import socket,os,json,ipaddress
original=socket.socket.connect
create=socket.create_connection
def allowed(address):
 if isinstance(address,str):return True  # local Unix-domain socket
 host=address[0]
 if host=='localhost':return True
 try:return ipaddress.ip_address(host).is_loopback
 except ValueError:return False
def guard(self,address):
 if not allowed(address):
  logfile=os.environ.get('MANDATE_EGRESS_LOG')
  if logfile:
   with open(logfile,'a') as f:f.write(json.dumps({'event':'non_loopback_blocked','host_type':'nonlocal'})+'\n')
  raise PermissionError('Offline acceptance denies non-loopback connections')
 return original(self,address)
socket.socket.connect=guard
