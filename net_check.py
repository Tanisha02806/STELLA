import socket
import time

HOST, PORT = "api.tavily.com", 443
seen = set()
for family, _, _, _, addr in socket.getaddrinfo(HOST, PORT, type=socket.SOCK_STREAM):
    ip = addr[0]
    if ip in seen:
        continue
    seen.add(ip)
    label = "IPv6" if family == socket.AF_INET6 else "IPv4"
    start = time.perf_counter()
    try:
        with socket.create_connection((ip, PORT), timeout=6):
            print(f"OK    {label}  {ip}  {time.perf_counter() - start:.2f}s")
    except Exception as e:
        print(f"FAIL  {label}  {ip}  {time.perf_counter() - start:.2f}s  ({type(e).__name__})")