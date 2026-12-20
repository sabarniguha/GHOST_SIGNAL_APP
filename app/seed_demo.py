from datetime import datetime,timedelta,timezone
import httpx
BASE="http://127.0.0.1:8000"; now=datetime.now(timezone.utc)
samples=[
 {"entity":"Howrah - Sealdah route","topic":"train_status","value":"operating normally","source_name":"Rail bulletin","source_type":"official","observed_at":(now-timedelta(hours=3)).isoformat(),"location":"Kolkata","details":"Older scheduled service bulletin","dependency_group":"rail-bulletin"},
 {"entity":"Howrah - Sealdah route","topic":"train_status","value":"delayed","source_name":"Station volunteer","source_type":"community","observed_at":(now-timedelta(minutes=12)).isoformat(),"location":"Kolkata","details":"Recent report of delay due to fog","dependency_group":"station-observation"},
 {"entity":"Howrah - Sealdah route","topic":"train_status","value":"delayed","source_name":"Passenger report","source_type":"user","observed_at":(now-timedelta(minutes=10)).isoformat(),"location":"Kolkata","details":"Independent recent passenger report","dependency_group":"passenger-observation"}]
with httpx.Client(timeout=10) as client:
 for item in samples:
  r=client.post(f"{BASE}/signals",json=item); r.raise_for_status(); print("Added:",r.json()["id"])
print("Simulated demo signals uploaded; these are not live train data.")
