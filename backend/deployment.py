"""Separate local, synthetic HTTPS and private registry profiles."""
import os,re,threading,hmac
from urllib.parse import urlsplit
from starlette.responses import JSONResponse

class Settings:
    def __init__(self):
        self.mode=os.getenv('DIAVIFIN_DEPLOYMENT_MODE','local')
        self.registry=self.mode=='tls-registry'
        self.tls=self.mode in {'tls-pilot','tls-registry'}
        def flag(name):
            value=os.getenv(name,'0')
            if value not in ('0','1'):raise RuntimeError(name+' must be 0 or 1')
            return value=='1'
        self.require_mfa=flag('DIAVIFIN_REQUIRE_MFA')
        self.require_write_policy=flag('DIAVIFIN_REQUIRE_WRITE_POLICY')
        self.require_read_policy=flag('DIAVIFIN_REQUIRE_READ_POLICY')
        self.hosted_neon_recipe=flag('DIAVIFIN_HOSTED_NEON_RECIPE')
        if self.hosted_neon_recipe and (not self.tls or not all((self.require_mfa,self.require_read_policy,self.require_write_policy))):
            raise RuntimeError('Hosted Neon recipe requires private TLS, MFA and explicit read/write policies')
        self.budget_read_profile=os.getenv('DIAVIFIN_BUDGET_READ_PROFILE','off')
        if self.budget_read_profile!='off':
            if (self.budget_read_profile!='isolated' or self.mode!='local'
                    or not all((self.require_mfa,self.require_read_policy,self.require_write_policy))
                    or os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1'
                    or os.getenv('DIAVIFIN_RECIPE_NO_DOTENV')!='1'
                    or not os.getenv('DIAVIFIN_BUDGET_READ_CONFIG')
                    or not os.getenv('DIAVIFIN_DATABASE_URL','').startswith('sqlite:///')
                    or os.getenv('DATABASE_URL') or os.getenv('DIAVIFIN_CLOUD_MIRROR','0')!='0'):
                raise RuntimeError('Isolated budget reader requires a separate local pilot, MFA and explicit policies')
        self.proxy_token=os.getenv('DIAVIFIN_INTERNAL_PROXY_TOKEN','')
        if self.proxy_token and (not self.tls or not re.fullmatch(r'[0-9a-f]{64}',self.proxy_token)):
            raise RuntimeError('Invalid internal proxy configuration')
        self.origin=None
        self.host=None
        if self.mode not in {'local','tls-pilot','tls-registry'}:
            raise RuntimeError('Unknown deployment mode')
        if self.registry:
            if (self.proxy_token or self.hosted_neon_recipe
                    or not all((self.require_mfa,self.require_read_policy,self.require_write_policy))
                    or os.getenv('DIAVIFIN_SYNTHETIC_PILOT','0')!='0'):
                raise RuntimeError('Private registry requires direct TLS, MFA and explicit policies')
            self.origin=os.getenv('DIAVIFIN_REGISTRY_ORIGIN','')
            match=re.fullmatch(r'https://localhost:([1-9][0-9]{3,4})',self.origin)
            if not match or not 1024<=int(match[1])<=65535:
                raise RuntimeError('Private loopback HTTPS origin required')
            self.host='localhost'
            self.authority='localhost:'+match[1]
        elif self.tls:
            if os.getenv('DIAVIFIN_SYNTHETIC_PILOT')!='1':
                raise RuntimeError('TLS pilot requires explicit synthetic-only acknowledgement')
            value=os.getenv('DIAVIFIN_PILOT_ORIGIN','')
            u=urlsplit(value)
            if (u.scheme!='https' or not u.hostname or not re.fullmatch(r'[a-z0-9][a-z0-9.-]*[a-z0-9]|[a-z0-9]',u.hostname) or u.username or u.password or u.path or u.query or u.fragment or value!='https://'+u.netloc or u.netloc!=u.netloc.lower()):
                raise RuntimeError('Provide an exact lowercase HTTPS pilot origin without path')
            if u.port is not None and not 1<=u.port<=65535:raise RuntimeError('Invalid pilot port')
            self.origin=value;self.host=u.hostname;self.authority=u.netloc
    def proxy_authorized(self, token):
        return not self.proxy_token or (isinstance(token,str) and token.isascii() and hmac.compare_digest(self.proxy_token,token))
    @property
    def hosts(self):
        return [self.host] if self.tls else ['localhost','127.0.0.1','[::1]','testserver']

settings=Settings()

# Bounded body admission in the optional TLS pilot. Do not rely solely on
# Content-Length, which may be absent or misleading with chunked requests.
class BodyAdmission:
    def __init__(self,app):
        self.app=app;self.slots=threading.BoundedSemaphore(8)
    async def __call__(self,scope,receive,send):
        if scope['type']!='http' or scope['method'] in {'GET','HEAD','OPTIONS'}:
            return await self.app(scope,receive,send)
        path=scope.get('path','')
        # The original import document is bounded in BOTH local and TLS modes.
        source_path='/import-center/' in path and path.rsplit('/',1)[-1] in {'inspect','convert','preview','commit'}
        if not settings.tls and not source_path:
            return await self.app(scope,receive,send)
        limit=4*1024*1024 if source_path else (16*1024 if path.endswith('/login') else 32*1024*1024)
        async def reject(code,msg):
            await JSONResponse({'detail':msg},status_code=code,headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})(scope,receive,send)
        if not self.slots.acquire(blocking=False):return await reject(503,'Serveur occupé. Réessayer plus tard.')
        try:
            headers=dict(scope['headers']);raw=headers.get(b'content-length')
            if raw is not None:
                try:size=int(raw)
                except ValueError:return await reject(400,'Longueur invalide.')
                if size<0:return await reject(400,'Longueur invalide.')
                if size>limit:return await reject(413,'Requête trop volumineuse.')
            chunks=[];size=0
            while True:
                m=await receive()
                if m['type']=='http.disconnect':return
                if m['type']!='http.request':return await reject(400,'Requête invalide.')
                b=m.get('body',b'');size+=len(b)
                if size>limit:return await reject(413,'Requête trop volumineuse.')
                if b:chunks.append(b)
                if not m.get('more_body',False):break
            if raw is not None and int(raw)!=size:return await reject(400,'Longueur incohérente.')
            body=b''.join(chunks);chunks.clear();sent=False
            async def replay():
                nonlocal sent
                if not sent:sent=True;return {'type':'http.request','body':body,'more_body':False}
                return await receive()
            await self.app(scope,replay,send)
        finally:self.slots.release()
