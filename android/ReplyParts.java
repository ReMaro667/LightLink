package local.lightlink;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Split fences and explicit summary sections. Markup inside code is always literal. */
final class ReplyParts {
    private static final Pattern BOUNDARY=Pattern.compile(
            "(?im)^ {0,3}(?:(`{3,}|~{3,})([^\\n\\r]*)\\r?(?:\\n|$)"
            +"|<details( open)?>\\s*<summary>([^<>\\r\\n]{1,256})</summary>)|(</details>)[ \\t]*$");
    static final class Part {
        final String language, text;
        final List<Part> children;
        final boolean open;
        Part(String language,String text){this.language=language;this.text=text;children=null;open=false;}
        Part(String title,boolean open){language=null;text=title;children=new ArrayList<>();this.open=open;}
        boolean code(){return language!=null;}
    }
    static List<Part> parse(String raw){
        ArrayList<Part> parts=new ArrayList<>();
        List<Part> target=parts;
        Matcher lines=BOUNDARY.matcher(raw);
        String marker=null,language=null;
        int start=0,count=0;
        while(lines.find()){
            String fence=lines.group(1);
            if(marker==null&&count++>=100)break;
            if(fence==null){
                if(marker!=null)continue;
                if(lines.group(4)!=null&&target==parts){
                    addText(parts,raw.substring(start,lines.start()));
                    Part details=new Part(lines.group(4).trim(),lines.group(3)!=null);
                    parts.add(details);
                    target=details.children;
                }else if(lines.group(5)!=null&&target!=parts){
                    addText(target,raw.substring(start,lines.start()));
                    target=parts;
                }else continue;
                start=lines.end();
                continue;
            }
            String info=lines.group(2).trim();
            if(marker==null){
                if(fence.charAt(0)=='`'&&info.indexOf('`')>=0)continue;
                addText(target,raw.substring(start,lines.start()));
                marker=fence;
                language=info.isEmpty()?"代码":info.split("\\s+",2)[0];
                start=lines.end();
            }else if(info.isEmpty()&&fence.charAt(0)==marker.charAt(0)&&fence.length()>=marker.length()){
                String code=raw.substring(start,lines.start());
                if(code.endsWith("\r\n"))code=code.substring(0,code.length()-2);
                else if(code.endsWith("\n"))code=code.substring(0,code.length()-1);
                target.add(new Part(language,code));
                start=lines.end();
                marker=null;
            }
        }
        if(marker!=null)target.add(new Part(language,raw.substring(start)));
        else addText(target,raw.substring(start));
        return parts;
    }
    static void addText(List<Part> parts,String text){
        if(!text.trim().isEmpty())parts.add(new Part(null,text.trim()));
    }
}
