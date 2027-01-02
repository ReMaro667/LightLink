package local.lightlink;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.*;
import org.json.*;

/** Compiled separately on the host JVM. Never packaged with the phone app. */
public final class MobileContract {
    static void check(boolean ok,String desc){
        if(!ok)throw new AssertionError(desc);
    }
    static void testTurns() throws Exception{
        JSONArray lines=new JSONArray();
        lines.put(new JSONObject().put("role","me").put("text","开始"));
        lines.put(new JSONObject().put("role","codex").put("text","进度"));
        lines.put(new JSONObject().put("role","codex").put("text","结果"));
        lines.put(new JSONObject().put("role","me").put("text","继续"));
        lines.put(new JSONObject().put("role","codex").put("text","结果"));
        String original=lines.toString();
        List<ChatRows.Row> rows=ChatRows.group(lines);
        check(original.equals(lines.toString()),"presentation changed wire rows");
        check(rows.size()==4&&rows.get(1).progress==1&&rows.get(3).header,"legacy boundaries");
        for(int i=0;i<5;i++)lines.getJSONObject(i).put("turnId","T");
        lines.getJSONObject(2).put("phase","final_answer");
        lines.put(new JSONObject().put("role","codex").put("text","next").put("turnId","U"));
        rows=ChatRows.group(lines);
        check(rows.size()==5&&rows.get(1).header&&!rows.get(3).header&&rows.get(4).header,"steering and adjacent turns");
        check(rows.get(1).answer.size()==3&&rows.get(1).progress==1,"copy includes task parts only");
        lines.getJSONObject(1).put("phase","final_answer");
        check(ChatRows.group(lines).get(1).progress==0,"multiple final chunks should stay visible");
        lines.getJSONObject(1).put("phase","partial_answer");
        check(ChatRows.group(lines).get(1).progress==0,"partial answer disappeared");
        lines.getJSONObject(4).put("activity",new JSONObject().put("files",2).put("commands",0));
        List<ChatRows.Row> activity=ChatRows.group(lines);
        check(activity.get(1).activity.equals("已编辑 2 个文件"),"counts missing from first header");
        check(activity.get(3).activity.isEmpty()&&activity.get(4).activity.isEmpty(),"duplicate or leaked activity");
        check(activity.get(1).answer.equals(rows.get(1).answer),"activity copied into chat text");
        lines.getJSONObject(4).getJSONObject("activity").put("files",3);
        check(!activity.get(1).same(ChatRows.group(lines).get(1)),"missed activity-only update");
    }
    static void testDrafts() throws Exception{
        testTurns();
        List<ReplyParts.Part> details=ReplyParts.parse("概述\n<details><summary>检查</summary>\n~~~text\n</details>\n~~~\n</details>\n结论");
        check(details.size()==3&&!details.get(1).open&&details.get(1).children.get(0).text.equals("</details>"),"code in disclosure");
        check(ReplyParts.parse("<details open><summary>说明</summary>内容</details>").get(0).open,"expanded disclosure");
        List<ReplyParts.Part> parts=ReplyParts.parse("例子\n\n```python\r\n  first()\r\n  second()\r\n```\r\n后续说明");
        check(parts.size()==3&&parts.get(1).language.equals("python"),"code language");
        check(parts.get(1).text.equals("  first()\r\n  second()"),"code whitespace");
        check(ReplyParts.parse("```\n  still typing").get(0).text.equals("  still typing"),"streaming block");
        check(ReplyParts.parse("~~~~js\n~~~\n~~~~").get(0).text.equals("~~~"),"nested fences");
        check(!ReplyParts.parse("text ```inline```").get(0).code(),"inline text is not a fence");
        check(ReplyParts.parse("first\n```sh\necho hi\n```\n~~~js\nx()\n~~~").size()==3,"adjacent blocks");
        DraftBook book=new DraftBook();
        book.put("p1/t1","第一份草稿");
        book.put("p2/t1","同名会话，不同项目");
        DraftBook.Pending sent=book.begin("p1/","第一条消息");
        book.put("p1/","断线后的新内容");
        DraftBook restored=new DraftBook();
        restored.restore(book.snapshot());
        check(restored.get("p1/t1").equals("第一份草稿"),"draft missing");
        check(restored.get("p2/t1").equals("同名会话，不同项目"),"mixed projects");
        check(restored.pending("p1/").id.equals(sent.id),"missing receipt id");
        String keep=restored.delivered("p1/","p1/new",restored.get("p1/"));
        check(keep.equals("断线后的新内容")&&restored.get("p1/new").equals(keep),"late receipt erased edits");
        check(restored.get("p1/")==null&&restored.pending("p1/")==null,"stale draft");
        restored.begin("p1/new","send");
        check(restored.delivered("p1/new","p1/new"," send ").isEmpty(),"sent draft leaked");
        for(int i=0;i<100;i++)restored.put("p1/"+i,String.join("",Collections.nCopies(8000,"字")));
        check(restored.snapshot().length()<100000,"state too large");
        restored.clear();check(restored.snapshot().equals("[]"),"different pairing");
        System.out.println("PASS drafts: restoration, separation, late acknowledgements, size bound, clear");
    }
    static String repeat(char c,int n){
        char[] chars=new char[n];Arrays.fill(chars,c);return new String(chars);
    }
    static void testComputers()throws Exception{
        String first="LC1|192.168.1.10|3456|"+repeat('a',64)+"|"+repeat('x',43);
        JSONObject config=new JSONObject().put("origin","https://203.0.113.5").put("pin",repeat('b',64))
                .put("request",repeat('c',64)).put("reply",repeat('d',64)).put("ticket",repeat('e',43));
        Link home=new Link(first+"\n"+config);
        Link work=new Link(first.replace(repeat('a',64),repeat('f',64)).replace('x','y'));
        ComputerBook book=ComputerBook.load(home.snapshot(),"old");
        check(book.selected.equals("old"),"legacy id");
        book=book.sync(home,"DESKTOP").rename("old"," 家里 ").add(work).sync(work,"DESKTOP");
        String other=book.selected;
        ComputerBook restored=ComputerBook.load(book.snapshot(),"");
        check(restored.entries.size()==2&&restored.selected.equals(other),"selection lost");
        check(restored.sync(home,"late")==restored,"late status changed another PC");
        check(new Link(restored.active().saved).remote==null,"unexpected relay");
        ComputerBook previous=restored.select("old");
        check(previous.active().title().equals("家里"),"lost alias");
        check(new Link(previous.active().saved).remote.direct(),"lost relay on upgrade");
        check(previous.active().saved.equals(home.snapshot()),"changed credential");
        DraftBook drafts=new DraftBook();
        String a=previous.active().draftKey("p",""),b=restored.active().draftKey("p","");
        drafts.begin(a,"first");drafts.put(b,"second");
        drafts.restore(drafts.snapshot());
        check(drafts.pending(b)==null&&drafts.pending(a)!=null&&"second".equals(drafts.get(b)),"crossed drafts");
        drafts.forget("old");
        check(drafts.pending(a)==null&&drafts.get(a)==null&&"second".equals(drafts.get(b)),"forget isolation");
        Map<String,JSONObject> shared=new LinkedHashMap<>();
        shared.put("shop",new JSONObject().put("name","商城后台"));
        shared.put("app",new JSONObject().put("name","轻连"));
        JSONArray inbox=new JSONArray()
                .put(new JSONObject().put("projectId","hidden").put("id","stale"))
                .put(new JSONObject().put("projectId","shop").put("id","1").put("title","订单"))
                .put(new JSONObject().put("projectId","app").put("id","1").put("title","Android").put("preview","心跳"))
                .put(new JSONObject().put("projectId","shop").put("id","2").put("title","库存"));
        ThreadIndex index=new ThreadIndex();
        index.update(new JSONObject().put("threads",inbox).put("version","v1"),shared.keySet());
        check(index.counts.get("shop")==2&&index.rows.size()==3,"hidden or miscounted");
        check(index.visible(shared,"","android").size()==1&&index.visible(shared,"shop","心跳").isEmpty(),"query scope");
        check(index.visible(shared,"","商城").size()==2&&index.visible(shared,"app","").size()==1,"project filter");
        ComputerBook marked=previous.remember("app","1").rename("old","家里").sync(home,"NEW");
        marked=ComputerBook.load(marked.snapshot(),"");
        check(index.resume(marked.active()).getString("projectId").equals("app"),"resume by project AND thread");
        check(index.resume(marked.select(other).active()).getString("projectId").equals("shop"),"first visit uses latest");
        check(marked.remember("shop","")==marked,"unsent chat replaced saved position");
        check(marked.add(home).active().thread.isEmpty(),"re-pair reused old position");
        index.clear();
        check(index.resume(marked.active())==null&&index.counts.isEmpty()&&index.version.isEmpty(),"stale inbox");
        ComputerBook paired=restored.add(new Link(first.replace('x','z')));
        check(paired.entries.size()==2&&!paired.entries.containsKey("old")&&paired.active().title().equals("家里"),"duplicate PC");
        check(paired.rename(paired.selected,"").active().title().equals("DESKTOP"),"clear alias");
        check(paired.remove(other).selected.equals(paired.selected),"forgot inactive PC");
        paired=paired.remove(paired.selected);
        check(paired.selected.equals(other),"removed active PC");
        check(ComputerBook.load(paired.remove(other).snapshot(),"").active()==null,"empty list");
        try{ComputerBook.load("{\"format\":2}","");throw new AssertionError("unknown format");}
        catch(JSONException expected){}
        System.out.println("PASS computers: migration, relay, same address and name, drafts, rename, re-pair, project filter, search and per-PC resume");
    }
    static JSONObject status(Link client,String key,String id)throws Exception{
        return client.post("status",new JSONObject().put("projectId",key).put("requestId",id));
    }
    public static void main(String[] args)throws Exception{
        testDrafts();testComputers();
        if(args.length==0)return;
        BufferedReader input=new BufferedReader(new InputStreamReader(System.in,StandardCharsets.UTF_8));
        String raw=input.readLine();
        String token=new Link(raw).post("pair",new JSONObject()).getString("token");
        Link client=new Link(raw.substring(0,raw.lastIndexOf('|')+1)+token);
        client.notifyOffline(Link.nextPresence());
        System.out.println("PASS offline over LAN");
        input.readLine();
        JSONObject state=client.post("status",new JSONObject().put("presenceSeq",Link.nextPresence()));
        check(state.optInt("syncVersion")>=1,"missing sync flag");
        JSONArray projects=state.getJSONArray("projects");
        List<String> ids=new ArrayList<>();
        for(int i=0;i<projects.length();i++){
            check(!projects.getJSONObject(i).has("path"),"path leaked");
            ids.add(projects.getJSONObject(i).getString("id"));
        }
        String project=ids.get(0);
        JSONObject initial=client.refresh("",null,ids,"","",true,()->true);
        JSONObject cached=client.refresh("",null,ids,initial.getString("version"),"",true,()->true);
        check(cached.optBoolean("unchanged")&&!cached.has("threads"),"missed version");
        JSONObject legacy=client.refresh("",null,ids,"","",false,()->true);
        JSONArray rows=initial.getJSONArray("threads");
        check(rows.length()==ids.size()*50&&legacy.getJSONArray("threads").length()==rows.length(),"merged list");
        check(rows.getJSONObject(0).getString("projectId").equals(ids.get(ids.size()-1)),"wrong order");
        System.out.println("PASS sync: "+rows.length()+" rows, "+initial.toString().getBytes(StandardCharsets.UTF_8).length+
                " bytes full, "+cached.toString().getBytes(StandardCharsets.UTF_8).length+" bytes unchanged");
        String req=UUID.randomUUID().toString();
        JSONObject send=new JSONObject().put("projectId",project).put("requestId",req).put("text","offline-test");
        client.post("send",send); // simulate losing the response before it reached the UI
        JSONObject receipt=status(client,project,req).getJSONObject("receipt");
        check("sent".equals(receipt.getString("state")),"receipt lost");
        String tid=receipt.getString("id");
        check(client.post("send",send).getString("id").equals(tid),"replay returned different id");
        JSONObject first=client.refresh(project,tid,ids,"","",true,()->true);
        Link.Transcript chat=new Link.Transcript();
        check(chat.apply(first).length()==2,"missing chat");
        JSONObject delta=client.refresh(project,tid,ids,first.getString("version"),chat.prefix,true,()->true);
        check(delta.has("lastMessage")&&!delta.has("messages"),"expected last message only");
        check(chat.apply(delta).getJSONObject(1).getString("text").equals("ok updated"),"bad chat merge");
        check(client.refresh(project,tid,ids,delta.getString("version"),chat.prefix,true,()->true).optBoolean("unchanged"),"chat cache");
        chat.clear();
        try{chat.apply(delta);throw new AssertionError("stale prefix accepted");}catch(JSONException expected){}
        System.out.println("PASS receipt and chat");
        input.readLine();
        check(!status(client,project,req).has("receipt"),"receipt in hidden project");
        JSONObject partial=client.refresh("",null,ids,initial.getString("version"),"",true,()->true);
        check(partial.optInt("failed")==1,"missing project error");
        check(partial.getJSONArray("threads").length()==rows.length()-50,"hidden rows remained");
        System.out.println("PASS project hidden");
        String rawB=input.readLine();
        String tokenB=new Link(rawB).post("pair",new JSONObject()).getString("token");
        Link second=new Link(rawB.substring(0,rawB.lastIndexOf('|')+1)+tokenB);
        ComputerBook book=ComputerBook.empty().add(client);
        String firstId=book.selected;
        book=book.add(second);
        String secondId=book.selected;
        for(int i=0;i<6;i++){
            boolean useFirst=i%2!=0;
            book=ComputerBook.load(book.select(useFirst?firstId:secondId).snapshot(),"");
            Link selected=new Link(book.active().saved);
            JSONObject response=status(selected,project,req);
            check(response.getJSONArray("projects").length()==(useFirst?4:1),"wrong host");
            if(i==0){
                check(response.getJSONArray("projects").getJSONObject(0).getString("id").equals(project),"same project fixture");
                selected.post("send",new JSONObject().put("text","second-test").put("projectId",project).put("requestId",req));
            }
        }
        System.out.println("PASS switching between two paired PCs");
        input.readLine();
        try{
            client.post("status",new JSONObject());
            throw new AssertionError("old token accepted");
        }catch(Link.Rejected e){check(e.status==401,"wrong rejection");}
        Link remaining=new Link(book.select(secondId).active().saved);
        check("sent".equals(status(remaining,project,req).getJSONObject("receipt").getString("state")),"other PC revoked");
        System.out.println("PASS disconnected one PC, second still paired");
    }
}
