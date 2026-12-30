package local.lightlink;

import android.graphics.Typeface;
import android.text.*;
import android.text.style.*;
import android.view.*;
import android.widget.*;
import java.util.Arrays;
import org.commonmark.node.*;
import org.commonmark.parser.Parser;
import org.commonmark.ext.gfm.strikethrough.*;
import org.commonmark.ext.gfm.tables.*;

/** Render locally to selectable Android text. Never load images, execute HTML or launch URIs. */
final class Markdown {
    private static final Parser PARSER=Parser.builder().extensions(Arrays.asList(
            StrikethroughExtension.create(),TablesExtension.create())).build();
    private final Main a;
    private final LinearLayout parent;
    private SpannableStringBuilder out=new SpannableStringBuilder();
    private int budget=4500;
    Markdown(Main app,LinearLayout parent){a=app;this.parent=parent;}

    void render(String source){
        int before=parent.getChildCount();
        try{
            if(source.length()>64000)throw new IllegalArgumentException();
            Node root=PARSER.parse(source);
            for(Node n=root.getFirstChild();n!=null;n=n.getNext()){
                if(n instanceof TableBlock){
                    flush();
                    table(n);
                }else{
                    if(out.length()>0)out.append("\n\n");
                    write(n,0);
                }
            }
            flush();
        }catch(RuntimeException tooComplex){
            parent.removeViews(before,parent.getChildCount()-before);
            out=new SpannableStringBuilder(source);
            flush();
        }
    }
    void flush(){
        if(out.length()==0)return;
        TextView text=a.label("",16,a.INK,false);
        text.setText(out);text.setTextIsSelectable(true);text.setLineSpacing(a.dp(5),1f);
        parent.addView(text);
        out=new SpannableStringBuilder();
    }
    void span(Object style,int start){
        if(start<out.length())out.setSpan(style,start,out.length(),Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
    }
    void write(Node n,int depth){
        if(depth>40||--budget<0)throw new IllegalArgumentException();
        int start=out.length();
        if(n instanceof Text)out.append(((Text)n).getLiteral());
        else if(n instanceof SoftLineBreak||n instanceof HardLineBreak)out.append('\n');
        else if(n instanceof Code){
            out.append(((Code)n).getLiteral());
            span(new TypefaceSpan("monospace"),start);
            span(new BackgroundColorSpan(a.SUB),start);
            span(new RelativeSizeSpan(.91f),start);
        }else if(n instanceof HtmlInline)out.append(((HtmlInline)n).getLiteral());
        else if(n instanceof HtmlBlock)out.append(((HtmlBlock)n).getLiteral());
        else if(n instanceof IndentedCodeBlock||n instanceof FencedCodeBlock){
            out.append(n instanceof IndentedCodeBlock?((IndentedCodeBlock)n).getLiteral():((FencedCodeBlock)n).getLiteral());
            span(new TypefaceSpan("monospace"),start);
        }else if(n instanceof ThematicBreak){
            out.append("────────────");span(new ForegroundColorSpan(a.LINE),start);
        }else{
            int number=n instanceof OrderedList?((OrderedList)n).getMarkerStartNumber():0;
            for(Node child=n.getFirstChild();child!=null;child=child.getNext()){
                if(child!=n.getFirstChild()&&(n instanceof BlockQuote||n instanceof ListBlock||n instanceof ListItem
                        ||n instanceof org.commonmark.ext.gfm.tables.TableRow||n instanceof TableBody||n instanceof TableBlock))
                    out.append(n instanceof org.commonmark.ext.gfm.tables.TableRow?"   ":"\n");
                if(child instanceof ListItem){
                    for(Node p=n.getParent();p!=null;p=p.getParent())if(p instanceof ListItem)out.append("    ");
                    out.append(n instanceof OrderedList?(number++)+".  ":"•  ");
                }
                write(child,depth+1);
            }
            if(n instanceof StrongEmphasis||n instanceof Heading)span(new StyleSpan(Typeface.BOLD),start);
            if(n instanceof Heading){
                int level=((Heading)n).getLevel();
                span(new RelativeSizeSpan(level==1?1.36f:level==2?1.22f:1.1f),start);
            }else if(n instanceof Emphasis)span(new StyleSpan(Typeface.ITALIC),start);
            else if(n instanceof Strikethrough)span(new StrikethroughSpan(),start);
            else if(n instanceof BlockQuote){
                span(new QuoteSpan(a.ACCENT),start);
                span(new LeadingMarginSpan.Standard(a.dp(9)),start);
                span(new ForegroundColorSpan(a.GRAY),start);
            }else if(n instanceof org.commonmark.node.Link||n instanceof Image){
                String url=n instanceof Image?((Image)n).getDestination():((org.commonmark.node.Link)n).getDestination();
                if(start==out.length())out.append(url);
                else if(!url.contentEquals(out.subSequence(start,out.length())))out.append(" (").append(url).append(")");
                span(new ForegroundColorSpan(a.ACCENT),start);
            }
        }
    }
    void table(Node table){
        HorizontalScrollView pan=new HorizontalScrollView(a);
        TableLayout grid=new TableLayout(a);pan.addView(grid);
        a.box(pan,a.SUB,10);
        int cells=0;
        for(Node section=table.getFirstChild();section!=null;section=section.getNext()){
            for(Node row=section.getFirstChild();row!=null;row=row.getNext()){
                android.widget.TableRow line=new android.widget.TableRow(a);
                if(section instanceof TableHead)line.setBackgroundColor(a.MINT);
                for(Node n=row.getFirstChild();n!=null;n=n.getNext()){
                    if(++cells>180)throw new IllegalArgumentException();
                    TableCell cell=(TableCell)n;
                    write(n,0);
                    TextView text=a.label("",14,a.INK,cell.isHeader());
                    text.setText(out);out=new SpannableStringBuilder();
                    text.setMaxWidth(a.dp(240));text.setTextIsSelectable(true);
                    text.setPadding(a.dp(12),a.dp(9),a.dp(12),a.dp(9));
                    if(cell.getAlignment()==TableCell.Alignment.RIGHT)text.setGravity(Gravity.END);
                    if(cell.getAlignment()==TableCell.Alignment.CENTER)text.setGravity(Gravity.CENTER_HORIZONTAL);
                    line.addView(text);
                }
                if(grid.getChildCount()>0)a.divider(grid);
                grid.addView(line);
            }
        }
        if(parent.getChildCount()>0)a.gap(parent,8);
        parent.addView(pan,new LinearLayout.LayoutParams(-1,-2));
        if(table.getNext()!=null)a.gap(parent,8);
    }
}
