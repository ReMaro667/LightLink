package local.lightlink;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import javax.net.ssl.*;
import org.json.JSONObject;
import org.json.JSONArray;
import org.json.JSONException;
import java.util.ArrayList;
import java.util.List;
import java.util.Base64;
import java.util.function.IntConsumer;
import java.util.function.BooleanSupplier;
import java.util.concurrent.CancellationException;

final class Link {
    private static long lastPresence;
    // Allocate on the UI thread before scheduling network work, including across reconnects.
    static synchronized long nextPresence(){
        return lastPresence=Math.max(lastPresence+1,System.currentTimeMillis());
    }

    void notifyOffline(long seq)throws Exception{
        post("status",new JSONObject().put("offline",true).put("presenceSeq",seq));
    }

    volatile String endpoint;
    volatile Remote remote;
    volatile boolean away;
    private String settings="";
    private long probeAt;
    volatile long latency;
    final String token;
    final String pin;
    final SSLContext context;

    Link(String payload) throws Exception {
        String[] saved=payload.split("\n",2);
        if(saved.length==2){
            settings=saved[1];
            JSONObject config=new JSONObject(settings);
            remote=new Remote(config);
            if(config.optBoolean("remoteFirst")){
                away=true;
                probeAt=System.nanoTime()+30000000000L;
            }
        }
        String[] fields=saved[0].split("\\|");
        if (fields.length!=5 || !fields[0].equals("LC1") || !fields[1].matches("[0-9.]+")
                || !fields[2].matches("[0-9]{1,5}") || !fields[3].matches("[a-f0-9]{64}")
                || !fields[4].matches("[a-zA-Z0-9_-]{32,64}")
                || !(away&&fields[1].equals("127.0.0.1"))&&!InetAddress.getByName(fields[1]).isSiteLocalAddress()) {
            throw new IOException("请扫描电脑端显示的轻连二维码");
        }
        endpoint="https://"+fields[1]+":"+fields[2];
        pin=fields[3];
        token=fields[4];
        context=pinnedTLS(pin);
    }

    static SSLContext pinnedTLS(String pin)throws Exception{
        if(!pin.matches("[0-9a-f]{64}"))throw new IOException("服务器证书指纹无效");
        byte[] expected=new byte[32];
        for(int i=0;i<32;i++) expected[i]=(byte)Integer.parseInt(pin.substring(i*2,i*2+2),16);
        SSLContext context=SSLContext.getInstance("TLS");
        context.init(null,new TrustManager[]{new X509TrustManager() {
            public X509Certificate[] getAcceptedIssuers(){return new X509Certificate[0];}
            public void checkClientTrusted(X509Certificate[] c,String auth) throws CertificateException {
                throw new CertificateException("Unsupported");
            }
            public void checkServerTrusted(X509Certificate[] c,String auth) throws CertificateException {
                try {
                    if(c==null || c.length==0) throw new CertificateException("No certificate");
                    c[0].checkValidity();
                    byte[] digest=MessageDigest.getInstance("SHA-256").digest(c[0].getEncoded());
                    if(!MessageDigest.isEqual(expected,digest)) throw new CertificateException("Pin mismatch");
                } catch(NoSuchAlgorithmException e){throw new CertificateException(e);}
            }
        }},null);
        return context;
    }

    String snapshot(){
        return "LC1|"+endpoint.substring(8).replace(':','|')+"|"+pin+"|"+token
                +(settings.isEmpty()?"":"\n"+settings);
    }

    JSONObject post(String method,JSONObject data) throws Exception {
        Remote active=remote;
        if(!method.equals("status")){
            if(away && active!=null && !method.equals("pair"))return active.post(method,data,token);
            return local(method,data);
        }
        // The desktop checks this capability on every status, including relay-only
        // heartbeats that skip the periodic LAN probe.
        data.put("directRelay",true);
        boolean leaving=data.optBoolean("offline");
        long start=System.nanoTime();
        if((!away || active==null || (!leaving&&start>=probeAt))&&!endpoint.startsWith("https://127.0.0.1:")){
            JSONObject status=null;
            try{
                status=local(method,data);
            }catch(Rejected rejected){throw rejected;}
            catch(IOException unavailable){
                if(active==null)throw unavailable;
                probeAt=System.nanoTime()+30000000000L;
            }
            if(status!=null){
                if(leaving)return status;
                away=false;
                latency=(System.nanoTime()-start)/1000000L;
                JSONObject config=status.optJSONObject("remote");
                String next=config==null?"":config.toString();
                if(!next.equals(settings)){
                    remote=config==null?null:new Remote(config);
                    settings=next;
                }
                return status;
            }
        }
        start=System.nanoTime();
        JSONObject result;
        try{result=active.post(method,data,token);}
        catch(Exception failed){probeAt=0;throw failed;}
        away=true;
        latency=(System.nanoTime()-start)/1000000L;
        String ip=result.optString("lan");
        if(ip.matches("[0-9.]+") && InetAddress.getByName(ip).isSiteLocalAddress()){
            String next="https://"+ip+endpoint.substring(endpoint.lastIndexOf(':'));
            if(!next.equals(endpoint)){endpoint=next;probeAt=0;}
        }
        return result;
    }

    JSONObject local(String method,JSONObject data) throws Exception {
        HttpsURLConnection conn=(HttpsURLConnection)new URL(endpoint+"/"+method).openConnection(Proxy.NO_PROXY);
        conn.setSSLSocketFactory(context.getSocketFactory());
        // The authenticated relay may report a changed DHCP address. The QR fingerprint
        // remains mandatory even if that address differs from the original certificate SAN.
        final String host=conn.getURL().getHost();
        conn.setHostnameVerifier((name,session)->{
            try{
                if(!host.equals(name))return false;
                byte[] hash=MessageDigest.getInstance("SHA-256").digest(session.getPeerCertificates()[0].getEncoded());
                for(int i=0;i<hash.length;i++)
                    if((hash[i]&255)!=Integer.parseInt(pin.substring(2*i,2*i+2),16))return false;
                return true;
            }catch(Exception e){return false;}
        });
        conn.setInstanceFollowRedirects(false);
        boolean ping=method.equals("status");
        boolean leaving=ping&&data.optBoolean("offline");
        conn.setConnectTimeout(leaving?500:ping?(remote==null?2500:1400):6000);
        conn.setReadTimeout(leaving?800:ping?3000:50000);
        conn.setRequestMethod("POST");
        conn.setRequestProperty("Authorization","Bearer "+token);
        conn.setRequestProperty("Content-Type","application/json");
        conn.setDoOutput(true);
        byte[] body=data.toString().getBytes(StandardCharsets.UTF_8);
        conn.setFixedLengthStreamingMode(body.length);
        try {
            try(OutputStream out=conn.getOutputStream()){out.write(body);}
            int code=conn.getResponseCode();
            try(InputStream in=code==200?conn.getInputStream():conn.getErrorStream()){
                if(in==null) throw new Rejected(code,"HTTP "+code);
                ByteArrayOutputStream buffer=new ByteArrayOutputStream();
                byte[] bytes=new byte[8192];
                for(int n;(n=in.read(bytes))!=-1;) buffer.write(bytes,0,n);
                JSONObject result=new JSONObject(buffer.toString("UTF-8"));
                if(code!=200) throw new Rejected(code,result.optString("error","请求失败"));
                return result;
            }
        } finally {conn.disconnect();}
    }
    // URL-safe encoding avoids Android JSONObject escaping slash-heavy binary data.
    static final int MB=1024*1024;
    String upload(String project,String name,boolean image,InputStream in,int limit,IntConsumer progress)throws Exception{
        byte[] buf=new byte[45*1024];
        int total=0;
        String token=null;
        for(;;){
            int used=0;
            while(used<buf.length){
                int n=in.read(buf,used,buf.length-used);
                if(n<0)break;
                if(n==0)throw new IOException("读取附件失败");
                used+=n;
            }
            if(total+used>limit||image&&total+used>8*MB)
                throw new IOException("图片单张最多 8 MB，附件合计最多 16 MB");
            progress.accept(total+used);
            JSONObject request=new JSONObject().put("projectId",project).put("offset",total)
                    .put("done",used<buf.length).put("bytes",Base64.getUrlEncoder().encodeToString(
                            used==buf.length?buf:java.util.Arrays.copyOf(buf,used)));
            if(token==null)request.put("name",name).put("image",image);
            else request.put("upload",token);
            JSONObject result=post("upload",request);
            total+=used;
            if(result.getInt("offset")!=total)throw new IOException("上传进度不符");
            token=result.getString("upload");
            if(used<buf.length)return token;
        }
    }
    void download(String project,JSONObject file,OutputStream out,int limit,IntConsumer progress)throws Exception{
        JSONObject request=new JSONObject().put("projectId",project);
        if(file.has("image"))request.put("image",file.getString("image")).put("id",file.optString("id"));
        else request.put("path",file.getString("path"));
        int offset=0,size=-1;
        String version="";
        do{
            progress.accept(offset);
            JSONObject part=post("download",request.put("offset",offset).put("version",version));
            if(offset==0){
                size=part.getInt("size");
                version=part.getString("version");
                if(size<0||size>limit)throw new IOException("文件过大");
            }
            byte[] bytes=Base64.getDecoder().decode(part.getString("bytes"));
            if(size!=part.getInt("size")||!version.equals(part.getString("version"))
                    ||offset+bytes.length>size||bytes.length==0&&offset<size)throw new IOException("文件已变化，请重新下载");
            out.write(bytes);
            offset+=bytes.length;
        }while(offset<size);
    }
    static final class Transcript {
        String prefix="";
        JSONArray messages;
        JSONArray apply(JSONObject data)throws JSONException{
            if(data.has("lastMessage")){
                if(prefix.isEmpty()||!prefix.equals(data.optString("prefix"))||messages==null||messages.length()<2){
                    clear();
                    throw new JSONException("Missing transcript prefix");
                }
                messages.put(messages.length()-1,data.getJSONObject("lastMessage"));
            }else{
                messages=data.getJSONArray("messages");
                prefix=data.optString("prefix","");
            }
            return messages;
        }
        void clear(){messages=null;prefix="";}
    }
    JSONObject refresh(String key,String thread,List<String> targets,String version,String prefix,
                       boolean fast,BooleanSupplier current) throws Exception {
        if(!current.getAsBoolean())throw new CancellationException();
        if(thread!=null){
            JSONObject req=new JSONObject().put("projectId",key).put("id",thread);
            if(fast)req.put("version",version).put("prefix",prefix);
            return post("read",req);
        }
        if(fast)return post("inbox",new JSONObject().put("projectIds",new JSONArray(targets)).put("version",version));
        return inbox(targets,current);
    }

    JSONObject inbox(List<String> targets,BooleanSupplier current) throws Exception {
        ArrayList<JSONObject> merged=new ArrayList<>();
        int failed=0;
        for(String target:targets){
            if(!current.getAsBoolean())throw new CancellationException();
            try{
                JSONArray rows=post("list",new JSONObject().put("projectId",target)).getJSONArray("threads");
                for(int i=0;i<rows.length();i++)merged.add(rows.getJSONObject(i).put("projectId",target));
            }catch(Rejected e){
                if(e.status==401||targets.size()==1)throw e;
                failed++;
            }
        }
        merged.sort((a,b)->Long.compare(b.optLong("updated"),a.optLong("updated")));
        return new JSONObject().put("threads",new JSONArray(merged)).put("failed",failed);
    }

    static class Rejected extends IOException {
        final int status;
        Rejected(int status,String message){super(message);this.status=status;}
    }
}
