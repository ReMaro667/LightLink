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
import java.util.function.BooleanSupplier;
import java.util.concurrent.CancellationException;

final class Link {
    final String endpoint;
    final String token;
    final String pin;
    final SSLContext context;

    Link(String payload) throws Exception {
        String[] fields=payload.split("\\|");
        if (fields.length!=5 || !fields[0].equals("LC1") || !fields[1].matches("[0-9.]+")
                || !fields[2].matches("[0-9]{1,5}") || !fields[3].matches("[a-f0-9]{64}")
                || !fields[4].matches("[a-zA-Z0-9_-]{32,64}")
                || !InetAddress.getByName(fields[1]).isSiteLocalAddress()) {
            throw new IOException("请扫描电脑端显示的轻连二维码");
        }
        endpoint="https://"+fields[1]+":"+fields[2];
        pin=fields[3];
        token=fields[4];
        byte[] expected=new byte[32];
        for(int i=0;i<32;i++) expected[i]=(byte)Integer.parseInt(pin.substring(i*2,i*2+2),16);
        context=SSLContext.getInstance("TLS");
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
    }

    JSONObject post(String method,JSONObject data) throws Exception {
        HttpsURLConnection conn=(HttpsURLConnection)new URL(endpoint+"/"+method).openConnection(Proxy.NO_PROXY);
        conn.setSSLSocketFactory(context.getSocketFactory());
        conn.setInstanceFollowRedirects(false);
        boolean ping=method.equals("status");
        conn.setConnectTimeout(ping?2500:6000);
        conn.setReadTimeout(ping?3000:50000);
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
