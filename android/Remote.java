package local.lightlink;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.Arrays;
import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLSocketFactory;
import org.json.*;

final class Remote {
    final String origin,ticket;
    private final SSLSocketFactory tls;
    final SecretKeySpec request,reply;
    private final SecureRandom random=new SecureRandom();
    private volatile String epoch;

    Remote(JSONObject settings)throws Exception {
        origin=settings.getString("origin");
        ticket=settings.getString("ticket");
        if(!ticket.matches("[A-Za-z0-9_-]{43}"))throw new IOException("中转配置无效");
        if(origin.matches("https://[0-9]{1,3}(?:\\.[0-9]{1,3}){3}")){
            String ip=origin.substring(8);
            InetAddress address=InetAddress.getByName(ip);
            if(!address.getHostAddress().equals(ip)||address.isLoopbackAddress()||address.isSiteLocalAddress()
                    ||address.isMulticastAddress()||address.isAnyLocalAddress()||address.isLinkLocalAddress())
                throw new IOException("中转地址无效");
            tls=Link.pinnedTLS(settings.getString("pin")).getSocketFactory();
        }else if(origin.matches("https://(?:[a-z0-9][a-z0-9-]*\\.)+[a-z]{2,63}")&&!settings.has("pin")){
            tls=null;
        }else throw new IOException("中转配置无效");
        request=key(settings.getString("request"));
        reply=key(settings.getString("reply"));
    }
    boolean direct(){return tls!=null;}

    static SecretKeySpec key(String hex)throws IOException {
        if(!hex.matches("[a-f0-9]{64}"))throw new IOException("密钥无效");
        byte[] raw=new byte[32];
        for(int i=0;i<raw.length;i++)raw[i]=(byte)Integer.parseInt(hex.substring(i*2,i*2+2),16);
        return new SecretKeySpec(raw,"AES");
    }

    byte[] exchange(String session,byte[] body,int timeout)throws Exception {
        boolean hello=body==null;
        HttpsURLConnection conn=(HttpsURLConnection)new URL(origin+(hello?"/session":"/exchange"))
            .openConnection(Proxy.NO_PROXY);
        if(tls!=null)conn.setSSLSocketFactory(tls);
        conn.setConnectTimeout(4000);
        conn.setReadTimeout(timeout);
        conn.setUseCaches(false);
        conn.setInstanceFollowRedirects(false);
        conn.setRequestProperty("Authorization","Bearer "+ticket);
        try{
            if(!hello){
                conn.setRequestMethod("POST");
                conn.setDoOutput(true);
                conn.setRequestProperty("Content-Type","application/octet-stream");
                conn.setRequestProperty("X-Epoch",session);
                conn.setFixedLengthStreamingMode(body.length);
                try(OutputStream out=conn.getOutputStream()){out.write(body);}
            }
            // An intermediary cannot revoke pairing or confirm a send via an HTTP status.
            if(conn.getResponseCode()!=200)throw new IOException("中转不可用");
            try(InputStream in=conn.getInputStream()){
                ByteArrayOutputStream buffer=new ByteArrayOutputStream();
                byte[] bytes=new byte[8192];
                for(int n;(n=in.read(bytes))!=-1;){
                    if(buffer.size()+n>(hello?32:8388608))throw new IOException("中转响应过大");
                    buffer.write(bytes,0,n);
                }
                return buffer.toByteArray();
            }
        }finally{conn.disconnect();}
    }

    JSONObject post(String method,JSONObject data,String token)throws Exception {
        String session=epoch;
        if(session==null){
            session=new String(exchange(null,null,5000),StandardCharsets.US_ASCII);
            if(!session.matches("[0-9a-f]{32}"))throw new IOException();
            epoch=session;
        }
        byte[] raw=new JSONObject().put("time",System.currentTimeMillis()/1000)
                .put("token",token).put("route","/"+method).put("data",data)
                .toString().getBytes(StandardCharsets.UTF_8);
        byte[] nonce=new byte[12];random.nextBytes(nonce);
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE,request,new GCMParameterSpec(128,nonce));
        cipher.updateAAD(session.getBytes(StandardCharsets.US_ASCII));
        byte[] packet=Arrays.copyOf(nonce,nonce.length+cipher.getOutputSize(raw.length));
        cipher.doFinal(raw,0,raw.length,packet,12);
        byte[] response;
        try{
            response=exchange(session,packet,method.equals("status")?6500:50000);
        }catch(IOException e){
            epoch=null;
            throw e;
        }
        if(response.length<28)throw new IOException();
        cipher.init(Cipher.DECRYPT_MODE,reply,new GCMParameterSpec(128,response,0,12));
        cipher.updateAAD(nonce);
        JSONArray decoded=new JSONArray(new String(cipher.doFinal(response,12,response.length-12),
                StandardCharsets.UTF_8));
        JSONObject result=decoded.getJSONObject(1);
        int code=decoded.getInt(0);
        if(code!=200)throw new Link.Rejected(code,result.optString("error","请求失败"));
        return result;
    }
}
