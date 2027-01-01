package local.lightlink;

import java.util.*;
import org.json.*;

/** Presentation only. Link.Transcript must retain the original rows for prefix deltas. */
final class ChatRows {
    static final class Row {
        final String key;
        final boolean me, header;
        final List<String> parts=new ArrayList<>();
        final List<String> attachments=new ArrayList<>();
        final List<String> answer;
        int progress;
        String activity="";
        boolean answerStarted;

        Row(String key,boolean me,List<String> answer){
            this.key=key;
            this.me=me;
            this.answer=answer;
            header=!me&&answer.isEmpty();
        }
        void add(String text,String phase){
            if(!me){
                answer.add(text);
                // A live or interrupted turn must always have readable text.
                // Old servers have no phases. Keep at least the last segment visible.
                if(!answerStarted)progress=parts.size();
                if("final_answer".equals(phase)||"partial_answer".equals(phase))answerStarted=true;
            }
            parts.add(text);
        }
        boolean same(Row other){
            return key.equals(other.key)&&header==other.header&&me==other.me
                    &&progress==other.progress&&activity.equals(other.activity)&&parts.equals(other.parts)
                    &&attachments.equals(other.attachments)
                    &&(!header||answer.equals(other.answer));
        }
    }

    private static String summary(JSONObject counts){
        if(counts==null)return "";
        int files=counts.optInt("files"),commands=counts.optInt("commands");
        String edits=files>0?"已编辑 "+files+" 个文件":"";
        String runs=commands>0?"已运行 "+commands+" 条命令":"";
        return edits.isEmpty()?runs:runs.isEmpty()?edits:edits+"  ·  "+runs;
    }

    static List<Row> group(JSONArray lines)throws JSONException{
        List<Row> rows=new ArrayList<>();
        Map<String,List<String>> answers=new HashMap<>();
        Map<String,Row> headers=new HashMap<>();
        Map<String,Integer> segments=new HashMap<>();
        String current="";
        Row row=null;
        int legacy=0;
        for(int i=0;i<lines.length();i++){
            JSONObject item=lines.getJSONObject(i);
            String text=item.getString("text");
            if(text.trim().isEmpty())continue;
            boolean me="me".equals(item.getString("role"));
            String id=item.optString("turnId","");
            if(id.isEmpty()&&me)legacy++;
            String turn=id.isEmpty()?"legacy:"+legacy:"turn:"+id;
            if(me||row==null||row.me||!turn.equals(current)){
                current=turn;
                int segment=segments.getOrDefault(turn,0);
                segments.put(turn,segment+1);
                row=new Row(turn+"/"+segment,me,answers.computeIfAbsent(turn,k->new ArrayList<>()));
                rows.add(row);
                if(row.header)headers.put(turn,row);
            }
            row.add(text,item.optString("phase",""));
            JSONArray files=item.optJSONArray("attachments");
            if(files!=null)for(int j=0;j<files.length();j++){
                String file=files.getJSONObject(j).toString();
                if(!row.attachments.contains(file))row.attachments.add(file);
            }
            String activity=summary(item.optJSONObject("activity"));
            if(!activity.isEmpty()){
                Row header=headers.get(turn);
                if(header==null){
                    // A tool may finish before the first word of the reply.
                    int segment=segments.get(turn);
                    segments.put(turn,segment+1);
                    header=new Row(turn+"/"+segment,false,row.answer);
                    headers.put(turn,header);
                    rows.add(header);
                    row=header;
                }
                header.activity=activity;
            }
        }
        return rows;
    }
}
