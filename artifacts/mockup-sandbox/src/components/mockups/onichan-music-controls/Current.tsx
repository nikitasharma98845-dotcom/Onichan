import './_group.css';
import { useState } from 'react';
import { Transport } from './_transport';
import type { RoomState } from './_room';
export function Current() {
const [unlocked,unlock]=useState(false); const [volume,setVolume]=useState(80); const [room,setRoom]=useState<RoomState>({type:'state',room_id:'r_reference',chat_title:'Friends listening room',host_id:7,share_url:'',version:1,status:'playing',track:{id:'abcdefghijk',title:'Reference song',duration_sec:210,thumbnail:null,added_by:'Host'},started_at:Date.now()-42000,position:42,server_now:Date.now(),up_next:[],queue_count:1});
return <main className="min-h-screen bg-background p-5 pt-10 text-foreground"><p className="mb-6 font-mono text-xs uppercase tracking-widest">Current music controls</p><Transport room={room} online canControl unlocked={unlocked} onUnlock={()=>unlock(true)} volume={volume} onVolume={setVolume} serverNow={()=>Date.now()} send={(payload)=>{if(payload.action==='pause'||payload.action==='resume') setRoom(r=>({...r,status:payload.action==='pause'?'paused':'playing'}));return true;}} /></main>;
}
