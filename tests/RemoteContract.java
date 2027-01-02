package local.lightlink;

import java.io.*;
import java.lang.reflect.Field;
import java.security.KeyStore;
import java.security.cert.CertificateFactory;
import java.util.UUID;
import javax.net.ssl.*;
import org.json.*;

public class RemoteContract {
    static void transfer(Link link,String key)throws Exception{
        byte[] data=new byte[800123];
        java.util.Arrays.fill(data,(byte)255);
        String token=link.upload(key,"报告.dat",false,new ByteArrayInputStream(data),16*Link.MB,n->{});
        byte[] png=java.util.Base64.getDecoder().decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=");
        String image=link.upload(key,"图.png",true,new ByteArrayInputStream(png),8*Link.MB,n->{});
        JSONObject message=new JSONObject().put("projectId",key).put("writable",true)
            .put("requestId",UUID.randomUUID().toString()).put("text","file fixture")
            .put("uploads",new JSONArray().put(token).put(image));
        String tid=link.post("send",message).getString("id");
        check(tid.equals(link.post("send",message).getString("id")),"file replay");
        JSONArray refs=link.post("read",new JSONObject().put("projectId",key).put("id",tid))
            .getJSONArray("messages").getJSONObject(1).getJSONArray("attachments");
        ByteArrayOutputStream preview=new ByteArrayOutputStream();
        link.download(key,refs.getJSONObject(0),preview,8*Link.MB,n->{});
        check(java.util.Arrays.equals(png,preview.toByteArray()),"picture download");
        JSONObject listing=link.post("files",new JSONObject().put("projectId",key).put("offset",0).put("path",""));
        JSONArray files=listing.getJSONArray("files");
        String path=refs.getJSONObject(1).getString("path");
        boolean found=false;
        for(int i=0;i<files.length();i++){
            String name=files.getJSONObject(i).getString("name");
            if(path.equals(name+"/报告.dat"))found=true;
        }
        check(found,"uploaded file missing");
        ByteArrayOutputStream out=new ByteArrayOutputStream();
        link.download(key,new JSONObject().put("path",path),out,128*Link.MB,n->{});
        check(java.util.Arrays.equals(out.toByteArray(),data),"download mismatch");
        System.out.println("PASS chunked upload, list, download and replay over "+(link.away?"relay":"LAN"));
    }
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

        if(fixture.has("invitation")){
            ComputerBook before=ComputerBook.load(fixture.optString("saved",""),"old");
            String code=fixture.getString("invitation");
            if(fixture.has("saved")){
                try{
                    new Remote.PairKey(code,ComputerBook.empty());
                    throw new AssertionError("sync key accepted on unrelated device");
                }catch(IOException expected){}
            }
            Remote.PairKey invite=new Remote.PairKey(" "+code+"\n",before);
            check(invite.channel.direct()==code.contains(":1.2.3.4:"),"relay pin missing");
            Field address=Remote.class.getDeclaredField("origin");
            address.setAccessible(true);
            address.set(invite.channel,fixture.getString("worker"));
            ComputerBook book=invite.connect(before);
            check(!fixture.has("saved")||"old".equals(book.selected),"reset existing phone");
            Link mobile=new Link(ComputerBook.load(book.snapshot(),"").active().saved);
            check(mobile.away&&mobile.remote!=null&&!mobile.snapshot().contains(code),"remote not saved");
            address.set(mobile.remote,fixture.getString("worker"));
            JSONObject status=mobile.post("status",new JSONObject());
            check(mobile.away&&status.getJSONArray("projects").length()==1,"first status tried LAN");
            check(mobile.post("list",new JSONObject()).has("threads"),"remote-only list");
            System.out.println("PASS "+(fixture.has("saved")?"paired phone remote sync":"first pairing and restart")+" without LAN or camera");
            return;
        }
        Link first=new Link(fixture.getString("saved"));
        JSONObject state=first.post("status",new JSONObject());
        String key=state.getJSONArray("projects").getJSONObject(0).getString("id");
        check(first.remote!=null&&!first.away,"LAN sync");
        transfer(first,key);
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
        transfer(link,key);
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
        JSONObject question=link.post("read",new JSONObject().put("projectId",key).put("id",tid)).getJSONObject("question");
        JSONObject reply=new JSONObject().put("projectId",key).put("id",tid)
            .put("questionId",question.getString("id")).put("answers",new org.json.JSONArray().put(1));
        check(link.post("answer",reply).getBoolean("ok"),"mobile answer");
        try{link.post("answer",reply);throw new AssertionError("mobile reply replay");}
        catch(Link.Rejected error){check(error.status==409,"stale mobile question");}
        System.out.println("PASS mobile question relay and replay rejection");
        JSONObject stop=new JSONObject().put("projectId",key).put("id",tid).put("stopId",chat.getString("stopId"));
        check(link.post("stop",stop).getBoolean("ok"),"stop active turn");
        try{link.post("stop",stop);throw new AssertionError("stop replay");}
        catch(Link.Rejected error){check(error.status==409,"stale stop");}
        check(link.post("read",new JSONObject().put("projectId",key).put("id",tid)).getBoolean("stopping"),"stopping");
        System.out.println("PASS remote stop and replay rejection");
        link.notifyOffline(Link.nextPresence());
        link.endpoint=old;
        Field probe=Link.class.getDeclaredField("probeAt");
        probe.setAccessible(true);
        probe.setLong(link,0);
        link.post("status",new JSONObject().put("presenceSeq",Link.nextPresence()));
        check(!link.away,"LAN recovery");
        System.out.println("PASS JVM -> HTTPS relay -> WSS PC, send/read/dedup, LAN recovery");
    }
}
