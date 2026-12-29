package local.lightlink;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Split fenced code without interpreting HTML, URLs, commands or language contents. */
final class ReplyParts {
    private static final Pattern FENCE=Pattern.compile("(?m)^ {0,3}(`{3,}|~{3,})([^\\n\\r]*)\\r?(?:\\n|$)");
    static final class Part {
        final String language, text;
        Part(String language,String text){this.language=language;this.text=text;}
        boolean code(){return language!=null;}
    }
    static List<Part> parse(String raw){
        ArrayList<Part> parts=new ArrayList<>();
        Matcher lines=FENCE.matcher(raw);
        String marker=null,language=null;
        int start=0;
        while(lines.find()){
            String fence=lines.group(1);
            String info=lines.group(2).trim();
            if(marker==null){
                if(fence.charAt(0)=='`'&&info.indexOf('`')>=0)continue;
                if(parts.size()>80)break;
                addText(parts,raw.substring(start,lines.start()));
                marker=fence;
                language=info.isEmpty()?"代码":info.split("\\s+",2)[0];
                start=lines.end();
            }else if(info.isEmpty()&&fence.charAt(0)==marker.charAt(0)&&fence.length()>=marker.length()){
                String code=raw.substring(start,lines.start());
                if(code.endsWith("\r\n"))code=code.substring(0,code.length()-2);
                else if(code.endsWith("\n"))code=code.substring(0,code.length()-1);
                parts.add(new Part(language,code));
                start=lines.end();
                marker=null;
            }
        }
        if(marker!=null)parts.add(new Part(language,raw.substring(start)));
        else addText(parts,raw.substring(start));
        return parts;
    }
    static void addText(List<Part> parts,String text){
        if(!text.trim().isEmpty())parts.add(new Part(null,text.trim()));
    }
}
