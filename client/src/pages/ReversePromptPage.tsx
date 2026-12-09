import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { supabase } from '@/lib/supabase';
import reversePromptImg from '@assets/img/mf-reverse-prompt-hero.png';

const apiRoot = '/api/reverse-prompt';
const maxUpload = 2_950_000;
const maxRequest = 4_000_000;
type Image = { base64: string; mime: string };
type Side = 'source' | 'candidate';
type Feature = 'vision' | 'generation' | 'completion';
type Job = { job_id: string; prompt?: string } & Record<string, unknown>;
type Health = Partial<Record<Feature,{ configured?: boolean }>>;
const cards = [
  ['description','Description'],['measurements','Pixel measurements'],['measurement_definitions','Measurement methods'],
  ['observations','Observations'],['interpretations','Interpretations'],['inferences','Inferences and uncertainty'],
  ['tokens','Extracted tokens'],['semantic_ir','Semantic IR'],['model_analysis','Optional model interpretation'],
  ['completion','Optional prompt completion'],['route','Routing'],['events','Run log'],['limits','Limits'],
] as const;

function reportText(v: unknown) {
  return typeof v === 'string' ? v : JSON.stringify(v, null, 2) ?? 'Not recorded.';
}
function readable(value: unknown) {
  return value !== null && typeof value === 'object' ? value as Record<string, unknown> : {};
}
function validJob(value: unknown): Job {
  const data = readable(value);
  if (!Object.keys(data).length) throw new Error('The service did not return an analysis receipt.');
  return { ...data, job_id: typeof data.job_id === 'string' ? data.job_id : crypto.randomUUID() } as Job;
}
async function imageBytes(file: File): Promise<Image> {
  const contents = new Uint8Array(await file.arrayBuffer());
  let binary='';
  for (let i=0;i<contents.length;i+=8192) binary+=String.fromCharCode(...Array.from(contents.subarray(i,i+8192)));
  return {base64:btoa(binary),mime:file.type};
}
function imageUrl(image: Image) {
  return 'data:'+image.mime+';base64,'+image.base64;
}
function serviceError(res: Response, data: unknown) {
  if (res.status === 401) return 'Your session expired or was not accepted. Sign out and back in.';
  if (res.status === 403) return 'This private workspace is not enabled for your account.';
  if (res.status === 404 || res.status === 503) return 'The private analysis service is not available.';
  const info = readable(data);
  const message = readable(info.error).message ?? info.message ?? info.detail;
  return typeof message === 'string' ? message.slice(0,300) : 'Analysis request failed (HTTP ' + res.status + ').';
}
async function request(path: string, token: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers);
  headers.set('Authorization','Bearer ' + token);
  const res = await fetch(apiRoot + path, { ...init, headers, cache:'no-store', redirect:'error', credentials:'same-origin' });
  if (res.headers.get('content-type')?.includes('application/json')) {
    const data: unknown = await res.json();
    if (!res.ok) throw new Error(serviceError(res,data));
    return data;
  }
  throw new Error(res.ok ? 'The server has not connected this route to the private analysis service.' : serviceError(res,null));
}
function json(body: unknown): RequestInit {
  const encoded=JSON.stringify(body);
  if (new TextEncoder().encode(encoded).length > maxRequest) throw new Error('These images exceed the combined hosted request cap. Use smaller working copies; the app does not resize them silently.');
  return { method:'POST', headers:{'Content-Type':'application/json'}, body:encoded };
}

export default function ReversePromptPage() {
  const [token,setToken] = useState('');
  const [health,setHealth] = useState<Health | null>(null);
  const [files,setFiles] = useState<Partial<Record<Side,File>>>({});
  const [jobs,setJobs] = useState<Partial<Record<Side,Job>>>({});
  const [images,setImages] = useState<Partial<Record<Side,Image>>>({});
  const [status,setStatus] = useState('Sign in to check workspace availability.');
  const [error,setError] = useState(false);
  const [busy,setBusy] = useState(false);
  const [side,setSide] = useState<Side>('source');
  const [comparison,setComparison] = useState<unknown>(null);
  const [edits,setEdits] = useState<Record<string,string>>({});
  const current = useRef('');
  const alive = useRef(true);
  const locked = useRef(false);
  const button = 'rounded-lg px-4 py-2 border border-teal-300/50 bg-teal-950 hover:bg-teal-900 text-teal-100 disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline focus-visible:outline-2 focus-visible:outline-amber-200';
  const field = 'rounded-lg w-full bg-slate-950 border border-slate-500 text-slate-100 py-2 px-3 focus-visible:outline focus-visible:outline-2 focus-visible:outline-amber-200';
  function message(text: string, bad=false) { setError(bad); setStatus(text); }
  useEffect(()=>{
    alive.current = true;
    const { data: { subscription } } = supabase.auth.onAuthStateChange((_event,session)=>{
      const newToken = session?.access_token ?? '';
      if (current.current === newToken) return;
      current.current = newToken;
      setToken(newToken); setHealth(null); setJobs({}); setFiles({}); setImages({}); setEdits({}); setComparison(null);
      if (!newToken) { setStatus('Sign in to check workspace availability.'); setError(false); }
    });
    return ()=>{
      subscription.unsubscribe(); alive.current=false;
    };
  },[]);
  useEffect(()=>{
    if (!token) return;
    let active=true;
    setStatus('Checking private workspace…');
    request('/health',token).then(result=>{
      if (!active) return;
      const parsed=readable(result);
      if (!parsed.generation || !parsed.vision) throw new Error('Private analysis health contract is not available.');
      setHealth(parsed as Health); setError(false); setStatus('Private workspace connected. Choose an image to analyze.');
    }).catch(e=>{ if (active) {setError(true);setStatus(e instanceof Error ? e.message : 'Workspace unavailable.');} });
    return ()=>{active=false;};
  },[token]);
  async function action(label: string, fn: () => Promise<void>) {
    if (locked.current) return;
    locked.current=true; setBusy(true); message(label);
    const before=current.current;
    try { await fn(); }
    catch(e) {
      if (alive.current && before === current.current) {
        message(e instanceof Error ? e.message : 'Request failed.',true);
      }
    }
    finally { locked.current=false; if (alive.current) setBusy(false); }
  }
  function submitLogin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data=new FormData(event.currentTarget);
    event.currentTarget.reset();
    void action('Signing in…',async()=>{
      const { error: authError } = await supabase.auth.signInWithPassword({
        email: String(data.get('email') ?? '').trim(), password: String(data.get('password') ?? '')
      });
      if (authError) throw new Error('Sign-in failed. Check your existing Melodyfire credentials.');
    });
  }
  function showJob(value: unknown, target: Side, image: Image) {
    const job=validJob(value);
    if (!alive.current || current.current !== token) return false;
    setImages(prev=>({...prev,[target]:image})); setJobs(prev=>({...prev,[target]:job}));
    setComparison(null); setSide(target);
    return true;
  }
  function analyze(event: FormEvent, target: Side) {
    event.preventDefault();
    if (!health || !token) return;
    const image=files[target];
    if (!image || !['image/png','image/jpeg','image/webp'].includes(image.type)) {message('Choose a PNG, JPEG or WebP image.',true);return;}
    if (image.size > maxUpload) {message('Choose an image no larger than 2.95 MB for this hosted route.',true);return;}
    void action('Analyzing '+target+'…',async()=>{
      const payload=await imageBytes(image);
      const result=readable(await request('/analyze',token,json({image_base64:payload.base64})));
      if (showJob(result.analysis??result,target,payload)) message('Analysis ready. Measurements and inferred descriptions are separate.');
    });
  }
  function generate(kind:'reference'|'model') {
    const job=jobs.source;
    const image=images.source;
    if (!job || !image || !health) return;
    if (kind==='model' && (!health.generation?.configured || !window.confirm('Send the normalized source image to the configured OpenAI generation provider? This may incur API costs.'))) return;
    void action(kind==='model'?'Generating candidate…':'Creating pixel-preserving reference…',async()=>{
      if (kind==='reference') {
        if (showJob({...job,job_id:crypto.randomUUID(),route:{ mode:'local_reference_control',changed_pixels:0 }},'candidate',image)) message('Local reference control ready. The app reused the unchanged source bytes; this is not a reconstruction.');
        return;
      }
      const result=readable(await request('/generate',token,json({image_base64:image.base64,consent:true,prompt:edits[job.job_id]??job.prompt})));
      if (typeof result.candidate_base64!=='string'||result.candidate_base64.length>24_000_000||!/^[A-Za-z0-9+/]+={0,2}$/.test(result.candidate_base64)||!['image/png','image/jpeg','image/webp'].includes(String(result.mime_type))) throw new Error('The generation service did not return a supported bounded image.');
      if (showJob(result.analysis,'candidate',{base64:result.candidate_base64,mime:String(result.mime_type)})) message('Model candidate ready. Compare with the source before judging fidelity.');
    });
  }
  function enhance(kind:'interpret'|'complete') {
    const job=jobs[side];const image=images[side];const feature=kind==='interpret'?'vision':'completion';
    if (!job || !image || !health?.[feature]?.configured) return;
    const disclosure=feature==='vision'
      ? 'Send the normalized selected image to the configured OpenAI vision provider? This may incur API costs.'
      : 'Send structured image evidence (not image bytes) to the provider configured for prompt completion? This may incur API costs.';
    if (!window.confirm(disclosure)) return;
    void action('Requesting '+feature+'…',async()=>{
      const result=readable(await request('/'+kind,token,json({image_base64:image.base64,consent:true})));
      const key=kind==='interpret'?'model_analysis':'completion';
      if (!result[key]) throw new Error('The configured provider did not return a verified response envelope.');
      if (alive.current && current.current===token) {setJobs(prev=>({...prev,[side]:{...job,[key]:result[key],...(result.events ? {events:result.events}: {})}}));message('Provider result ready. Local measurements are unchanged.');}
    });
  }
  function compare() {
    if (!health || !images.source || !images.candidate) return;
    const packet={image_base64:images.source.base64,candidate_base64:images.candidate.base64};
    void action('Comparing image evidence…',async()=>{
      const result=await request('/compare',token,json(packet));
      if (alive.current && current.current===token) {setComparison(result);message('Comparison receipt ready.');}
    });
  }
  const selected=jobs[side];
  const completed=readable(selected?.completion).prompt;
  return <div className="min-h-screen bg-slate-950 text-slate-100">
    <section className="relative border-b border-teal-200/20 overflow-hidden" aria-labelledby="rpe-heading">
      <img src={reversePromptImg} alt="" className="absolute inset-0 w-full h-full object-cover opacity-20" />
      <div className="relative max-w-5xl mx-auto px-6 pt-24 pb-12">
        <h1 id="rpe-heading" className="font-display text-4xl md:text-6xl font-bold mb-4">Reverse Prompt Engineer</h1>
        <p className="max-w-xl text-slate-200">Read an image in layers. Turn visible evidence into an editable reconstruction prompt, then measure what a candidate actually preserves.</p>
      </div>
    </section>
    <section className="max-w-5xl mx-auto px-6 py-8 space-y-6" aria-label="Private reverse prompt workspace">
      <p aria-live="polite" role="status" className={error?'text-rose-200':'text-teal-200'}>{status}</p>
      {!token ? <form className="max-w-md space-y-3 rounded-lg border border-slate-600 p-5" onSubmit={submitLogin}>
        <h2 className="text-xl font-semibold">Private workspace</h2>
        <p className="text-sm text-slate-300">Sign in with your existing Melodyfire account. No file is uploaded before the server confirms access.</p>
        <label className="block">Email<input className={field} name="email" type="email" autoComplete="username" required /></label>
        <label className="block">Password<input className={field} name="password" type="password" autoComplete="current-password" required /></label>
        <button className={button} disabled={busy}>Sign in</button>
      </form> : <button className={button} type="button" disabled={busy} onClick={()=>void supabase.auth.signOut({scope:'local'}).then(({error:signOutError})=>{if(signOutError)message('Sign-out could not be confirmed.',true);})}>Sign out</button>}
      {health && token && <>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {(['source','candidate'] as const).map(target=><article key={target} className="border border-slate-600 bg-slate-900 rounded-lg p-4 min-w-0">
            <h2 className="capitalize text-xl font-semibold">{target} image</h2>
            <form onSubmit={event=>analyze(event,target)} className="space-y-3 my-3">
              <label className="block text-sm" htmlFor={'rpe-file-'+target}>Select a PNG, JPEG, or WebP (2.95 MB per file)</label>
              <input id={'rpe-file-'+target} className={field} type="file" accept="image/png,image/jpeg,image/webp" required onChange={event=>{const file=event.currentTarget.files?.[0];setFiles(prev=>({...prev,[target]:file}));}} />
              <button disabled={busy} className={button}>Analyze {target}</button>
            </form>
            {images[target] && <img className="max-h-96 w-full object-contain rounded" src={imageUrl(images[target]!)} alt={'Analyzed '+target+' artwork'} />}
          </article>)}
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" className={button} disabled={busy||!jobs.source} onClick={()=>generate('reference')}>Create local reference control</button>
          <button type="button" className={button} disabled={busy||!jobs.source||!health.generation?.configured} onClick={()=>generate('model')}>Generate model candidate</button>
          <button type="button" className={button} disabled={busy||!jobs.source||!jobs.candidate} onClick={compare}>Compare</button>
        </div>
        <p className="text-sm text-slate-300">Compare has a combined request limit. Local reference is a pixel-preserving control, not a reconstruction. Remote actions require confirmation. A configured model is not a verified inference result.</p>
        {comparison !== null && <div className="rounded-lg border border-slate-600 p-4"><h2 className="text-xl font-semibold">Comparison receipt</h2><pre className="whitespace-pre-wrap break-words text-sm mt-3">{reportText(comparison)}</pre></div>}
        {selected && <article className="rounded-lg border border-slate-600 p-4">
          <h2 className="text-xl font-semibold mb-3">Analysis report</h2>
          <div className="flex flex-wrap gap-2 mb-3">
            {(['source','candidate'] as const).map(key=><button key={key} type="button" className={button+' capitalize'} disabled={!jobs[key]} aria-pressed={side===key} onClick={()=>setSide(key)}>{key}</button>)}
            <button type="button" className={button} disabled={busy||!health.vision?.configured} onClick={()=>enhance('interpret')}>Model interpretation</button>
            <button type="button" className={button} disabled={busy||!health.completion?.configured} onClick={()=>enhance('complete')}>Complete prompt</button>
          </div>
          <label htmlFor="rpe-prompt" className="block mb-2">Editable working prompt</label>
          <textarea id="rpe-prompt" rows={6} className={field} value={edits[selected.job_id] ?? selected.prompt ?? ''} onChange={event=>{const value=event.currentTarget.value;setEdits(prev=>({...prev,[selected.job_id]:value}));}} />
          {typeof completed==='string' && <button type="button" className={button+' mt-2'} onClick={()=>setEdits(prev=>({...prev,[selected.job_id]:completed}))}>Use completed prompt in editor</button>}
          <p className="text-sm text-slate-300 my-2">Source prompt edits change the prompt used for model generation, not measured evidence.</p>
          {cards.filter(([key])=>selected[key]!==undefined).map(([key,label])=><details key={key} className="border-t border-slate-700 py-2" open={key==='measurements'||undefined}>
            <summary className="cursor-pointer text-teal-200">{label}</summary>
            <pre className="whitespace-pre-wrap break-words text-sm mt-2">{reportText(selected[key])}</pre>
          </details>)}
        </article>}
      </>}
    </section>
  </div>;
}
