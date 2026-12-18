const CACHE_NAME='stock-lab-shell-v2-7-0';
const SHELL=['./','./index.html','./manifest.json','./icon.svg'];

self.addEventListener('install',event=>
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(cache=>cache.addAll(SHELL))
      .then(()=>self.skipWaiting())
  )
);

self.addEventListener('activate',event=>
  event.waitUntil(
    caches.keys()
      .then(keys=>Promise.all(
        keys.filter(key=>key.startsWith('stock-lab-')&&key!==CACHE_NAME)
          .map(key=>caches.delete(key))
      ))
      .then(()=>self.clients.claim())
  )
);

self.addEventListener('fetch',event=>{
  const url=new URL(event.request.url);
  if(event.request.method!=='GET'||url.origin!==self.location.origin)return;

  // Keep one canonical daily-data cache entry. The app adds a timestamp query
  // to bypass browser caches; caching that unique URL made offline fallback
  // impossible because the next request always had a different query string.
  if(url.pathname.endsWith('/data/daily.json.gz')){
    const canonicalRequest=new Request(url.origin+url.pathname);
    event.respondWith(
      fetch(event.request).then(response=>{
        if(response.ok){
          const copy=response.clone();
          caches.open(CACHE_NAME).then(cache=>cache.put(canonicalRequest,copy));
        }
        return response;
      }).catch(()=>caches.match(canonicalRequest).then(hit=>hit||Response.error()))
    );
    return;
  }

  const isShell=url.pathname.endsWith('/stock-lab/')||
    url.pathname.endsWith('/stock-lab/index.html')||
    url.pathname.endsWith('/stock-lab/manifest.json')||
    url.pathname.endsWith('/stock-lab/icon.svg');

  if(event.request.mode==='navigate'||isShell){
    event.respondWith(
      fetch(event.request).then(response=>{
        if(response.ok){
          const copy=response.clone();
          caches.open(CACHE_NAME).then(cache=>cache.put(event.request,copy));
        }
        return response;
      }).catch(()=>caches.match(event.request).then(hit=>hit||caches.match('./index.html')))
    );
  }
});
