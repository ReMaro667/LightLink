package local.lightlink;

import java.io.*;
import java.lang.reflect.Field;
import java.security.KeyStore;
import java.security.cert.CertificateFactory;
import java.util.UUID;
import javax.net.ssl.*;
import org.json.*;

public class RemoteContract {
    static void check(boolean ok,String msg){
        if(!ok)throw new AssertionError(msg);
    }
    public static void main(String[] args)throws Exception{
        BufferedReader input=new BufferedReader(new InputStreamReader(System.in,"UTF-8"));
        JSONObject fixture=new JSONObject(input.readLine());
        // Trust only the disposable local Worker certificate for the outer TLS layer.
        if(fixture.has("pem")){
            KeyStore ks=KeyStore.getInstance("PKCS12");
            ks.load(null,null);
            try(InputStream in=new FileInputStream(fixture.getString("pem"))){
                ks.setCertificateEntry("worker",CertificateFactory.getInstance("X.509").generateCertificate(in));
            }
            TrustManagerFactory trust=TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
            trust.init(ks);
            SSLContext ctx=SSLContext.getInstance("TLS");
            ctx.init(null,trust.getTrustManagers(),null);
            HttpsURLConnection.setDefaultSSLSocketFactory(ctx.getSocketFactory());
        }

        Link first=new Link(fixture.getString("saved"));
        JSONObject state=first.post("status",new JSONObject());
        String key=state.getJSONArray("projects").getJSONObject(0).getString("id");
        check(first.remote!=null&&!first.away,"LAN sync");
        if(first.remote.direct()){
            JSONObject bad=new JSONObject(state.getJSONObject("remote").toString());
            String pin=bad.getString("pin");
            bad.put("pin",(pin.startsWith("a")?"b":"a")+pin.substring(1));
            try{
                new Remote(bad).exchange(null,null,4000);
                throw new AssertionError("wrong pin accepted");
            }catch(SSLHandshakeException expected){}
            System.out.println("PASS invalid IP relay certificate rejected by JVM");
        }
        ComputerBook book=ComputerBook.load(fixture.getString("saved"),"first").sync(first,"home");
        String otherPin=first.pin.startsWith("a")?"b":"a";
        Link other=new Link(fixture.getString("saved").replace(first.pin,otherPin+first.pin.substring(1)));
        book=ComputerBook.load(book.add(other).snapshot(),"");
        check(new Link(book.active().saved).remote==null,"second PC inherited first relay");
        Link link=new Link(book.select("first").active().saved);
        check(link.remote!=null&&link.remote.ticket.equals(first.remote.ticket),"lost first relay on switch");
        if(fixture.has("pem")){
            Field address=Remote.class.getDeclaredField("origin");
            address.setAccessible(true);
            address.set(link.remote,fixture.getString("worker"));
        }
        String old=link.endpoint;
        link.endpoint=old.substring(0,old.lastIndexOf(':'))+":0";
        JSONObject relayed=link.post("status",new JSONObject());
        check(link.away&&relayed.getJSONArray("projects").getJSONObject(0).getString("id").equals(key),"Auto fallback");
        // Exercise fresh status objects during the 30 s remote-only interval.
        link.post("status",new JSONObject());
        link.post("status",new JSONObject().put("background",true));
        JSONObject data=new JSONObject().put("projectId",key).put("text","mobile relay test").put("writable",true)
                .put("requestId",UUID.randomUUID().toString());
        String tid=link.post("send",data).getString("id");
        check(tid.equals(link.post("send",data).getString("id")),"receipt replay");
        JSONObject chat=link.post("read",new JSONObject().put("projectId",key).put("id",tid));
        check(chat.getJSONArray("messages").getJSONObject(0).getString("text").equals("ok"),"read");
        JSONObject approval=chat.getJSONObject("approval");
        check(approval.getString("detail").equals("echo relay"),"approval text");
        JSONObject decision=new JSONObject().put("projectId",key).put("id",tid)
            .put("approvalId",approval.getString("id")).put("decision","once");
        check(link.post("approval",decision).getBoolean("ok"),"approve once");
        try{link.post("approval",decision);throw new AssertionError("approval replay");}
        catch(Link.Rejected error){check(error.status==409,"stale approval");}
        JSONObject question=link.post("read",new JSONObject().put("projectId",key).put("id",tid)).getJSONObject("desktopQuestion");
        JSONObject reply=new JSONObject().put("projectId",key).put("id",tid)
            .put("questionId",question.getString("id")).put("choices",new org.json.JSONArray().put(1));
        check(link.post("answer",reply).getBoolean("ok"),"desktop answer");
        try{link.post("answer",reply);throw new AssertionError("desktop reply replay");}
        catch(Link.Rejected error){check(error.status==409,"stale desktop question");}
        System.out.println("PASS desktop question relay and replay rejection");
        link.endpoint=old;
        Field probe=Link.class.getDeclaredField("probeAt");
        probe.setAccessible(true);
        probe.setLong(link,0);
        link.post("status",new JSONObject());
        check(!link.away,"LAN recovery");
        System.out.println("PASS JVM -> HTTPS relay -> WSS PC, send/read/dedup, LAN recovery");
    }
}
