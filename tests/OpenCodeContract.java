package local.lightlink;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.UUID;
import org.json.*;

/** Uses the production Android transport with an isolated OpenCode provider and model. */
public final class OpenCodeContract {
    static void check(boolean valid){if(!valid)throw new AssertionError("Unexpected OpenCode response");}
    public static void main(String[] args)throws Exception{
        BufferedReader input=new BufferedReader(new InputStreamReader(System.in,StandardCharsets.UTF_8));
        String raw=input.readLine();
        String token=new Link(raw).post("pair",new JSONObject()).getString("token");
        Link client=new Link(raw.substring(0,raw.lastIndexOf('|')+1)+token);
        JSONObject project=client.post("status",new JSONObject()).getJSONArray("projects").getJSONObject(0);
        check(project.getString("engine").equals("opencode"));
        String key=project.getString("id");
        JSONObject scope=new JSONObject().put("projectId",key);
        JSONArray rows=client.post("list",scope).getJSONArray("threads");
        check(rows.length()>=2);
        String existing=rows.getJSONObject(rows.length()-1).getString("id");
        for(boolean resume:new boolean[]{true,false}){
            JSONObject send=new JSONObject().put("projectId",key).put("requestId",UUID.randomUUID().toString())
                    .put("text","test-fifth");
            if(resume)send.put("id",existing);
            String id=client.post("send",send).getString("id");
            check(resume==existing.equals(id));
            check(client.post("send",send).getString("id").equals(id));
            JSONObject read=new JSONObject().put("projectId",key).put("id",id);
            long limit=System.currentTimeMillis()+30000;
            while(true){
                JSONObject result=client.post("read",read);
                check(result.optString("error").isEmpty());
                if(!result.optBoolean("busy")){
                    JSONArray messages=result.getJSONArray("messages");
                    JSONObject last=messages.getJSONObject(messages.length()-1);
                    check(last.getString("role").equals("opencode")&&last.getString("text").equals("OK-fifth"));
                    check(messages.getJSONObject(messages.length()-2).getString("text").equals("test-fifth"));
                    break;
                }
                check(System.currentTimeMillis()<limit);
                Thread.sleep(200);
            }
        }
        check(client.post("list",scope).getJSONArray("threads").length()==rows.length()+1);
        System.out.println("PASS Android Link -> HTTPS -> OpenCode: history, resume, new, duplicate receipt");
    }
}
