package local.lightlink;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.Arrays;
import java.util.Base64;
import javax.crypto.Mac;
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

    /** The desktop's relay administrator secret is never a mobile credential. */
    static final class PairKey {
        final Remote channel;
        final ComputerBook.Entry previous;
        final String code;
        private final Mac mac=Mac.getInstance("HmacSHA256");

        PairKey(String raw,ComputerBook book)throws Exception{
            code=raw.replaceAll("\\s","");String[] parts=code.split(":",-1);
            boolean sync=parts[0].equals("LLP2");
            int fields=parts.length-(sync?2:0);
            if(code.length()>512||(!sync&&!parts[0].equals("LLP1"))||(fields!=3&&fields!=4)
                    ||!parts[2].matches("[a-f0-9]{32}"))
                throw new IOException("请输入电脑生成的完整配对密钥");
            JSONObject settings=new JSONObject().put("origin","https://"+parts[1]);
            if(fields==4)settings.put("pin",parts[3]);
            ComputerBook.Entry found=null;
            String key=parts[2];
            if(sync){
                String prefix=parts[fields+1];
                if(!prefix.matches("[a-f0-9]{16}"))throw new IOException("密钥格式无效");
                for(ComputerBook.Entry row:book.entries.values())if(row.pin.startsWith(prefix))found=row;
                if(found==null)throw new IOException("这是已配对手机的同步密钥，请在原手机输入。换手机请先在电脑解除配对");
                key=new Link(found.saved).token;
            }
            previous=found;
            mac.init(new SecretKeySpec(key.getBytes(StandardCharsets.US_ASCII),"HmacSHA256"));
            settings.put("ticket",sync?parts[fields]:Base64.getUrlEncoder().withoutPadding().encodeToString(derive("ticket")));
            settings.put("request",hex(derive("request"))).put("reply",hex(derive("reply")));
            channel=new Remote(settings);
        }
        private byte[] derive(String label){
            return mac.doFinal((label+":"+code).getBytes(StandardCharsets.US_ASCII));
        }
        private String hex(byte[] data){
            StringBuilder b=new StringBuilder();
            for(byte value:data)b.append(Integer.toHexString(256+(value&255)).substring(1));
            return b.toString();
        }
        ComputerBook connect(ComputerBook book)throws Exception{
            JSONObject result=channel.post("pair",new JSONObject(),"invite");
            String pin=result.getString("pin");
            if(previous!=null&&!previous.pin.equals(pin))throw new IOException("电脑信息不匹配");
            String token=previous==null?result.getString("token"):new Link(previous.saved).token;
            JSONObject config=result.getJSONObject("remote").put("remoteFirst",true);
            Link next=new Link("LC1|"+result.getString("address")+"|"+result.getInt("port")+"|"+pin+"|"+token+"\n"+config);
            if(previous==null)return book.add(next);
            return book.select(previous.id).sync(next,previous.name);
        }
    }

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
            response=exchange(session,packet,method.equals("status")?6500:method.equals("pair")?12000:50000);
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
