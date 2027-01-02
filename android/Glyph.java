package local.lightlink;

import android.graphics.*;
import android.view.View;

/** All strokes use a 24-unit grid. The tap target is independent of glyph size. */
final class Glyph extends View {
    final String kind;
    final int size;
    final Paint pen=new Paint(Paint.ANTI_ALIAS_FLAG);
    final RectF bounds=new RectF();
    final Path path=new Path();
    Glyph(Main app,String kind,int color,int size,int area,String description,OnClickListener tap){
        super(app);
        this.kind=kind;this.size=app.dp(size);
        pen.setStyle(Paint.Style.STROKE);
        pen.setColor(color);pen.setStrokeWidth(1.85f);
        pen.setStrokeCap(Paint.Cap.ROUND);pen.setStrokeJoin(Paint.Join.ROUND);
        setMinimumWidth(app.dp(area));setMinimumHeight(app.dp(area));
        if(tap!=null){setContentDescription(description);setOnClickListener(tap);setFocusable(true);}
        else setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
    }
    void rect(Canvas c,float l,float t,float r,float b,float radius){
        bounds.set(l,t,r,b);c.drawRoundRect(bounds,radius,radius,pen);
    }
    void line(Canvas c,float x,float y,float u,float v){c.drawLine(x,y,u,v,pen);}
    protected void onDraw(Canvas c){
        c.translate(getWidth()/2f,getHeight()/2f);
        c.scale(size/24f,size/24f);
        path.reset();
        switch(kind){
        case "question":
            c.drawCircle(0,0,9,pen);
            path.moveTo(-3,-3);path.cubicTo(-3,-7,4,-7,3,-2);
            path.cubicTo(3,0,0,0,0,2);c.drawPath(path,pen);c.drawPoint(0,5,pen);break;
        case "arrow":
            line(c,-8,0,8,0);line(c,2,-6,8,0);line(c,2,6,8,0);break;
        case "mic":
            rect(c,-3.5f,-10,3.5f,3,4);c.drawArc(-7,-8,7,6,0,180,false,pen);
            line(c,0,6,0,10);line(c,-3,10,3,10);break;
        case "pen":
            path.moveTo(-9,9);path.lineTo(-8,4);path.lineTo(5,-9);path.lineTo(9,-5);
            path.lineTo(-4,8);path.close();c.drawPath(path,pen);line(c,2,-6,6,-2);break;
        case "drawer":
            rect(c,-9,-8,9,8,3);line(c,-3,-8,-3,8);break;
        case "compose":
            path.moveTo(-1,-8);path.lineTo(-6,-8);path.quadTo(-9,-8,-9,-5);
            path.lineTo(-9,6);path.quadTo(-9,9,-6,9);path.lineTo(6,9);
            path.quadTo(9,9,9,6);path.lineTo(9,1);c.drawPath(path,pen);
            path.reset();path.moveTo(-3,3);path.lineTo(-2,-1);path.lineTo(7,-10);
            path.lineTo(10,-7);path.lineTo(1,2);path.close();c.drawPath(path,pen);break;
        case "plus": line(c,-7,0,7,0);line(c,0,-7,0,7);break;
        case "send": line(c,0,8,0,-7);line(c,-6,-1,0,-7);line(c,0,-7,6,-1);break;
        case "stop":
            pen.setStyle(Paint.Style.FILL);
            rect(c,-8,-8,8,8,2);
            pen.setStyle(Paint.Style.STROKE);break;
        case "close": line(c,-6,-6,6,6);line(c,-6,6,6,-6);break;
        case "check": line(c,-8,0,-2,6);line(c,-2,6,8,-6);break;
        case "chevron": line(c,-6,-3,0,3);line(c,0,3,6,-3);break;
        case "search": c.drawCircle(-2,-2,6.8f,pen);line(c,3,3,9,9);break;
        case "terminal":
            rect(c,-10,-9,10,9,3);line(c,-6,-3,-3,0);line(c,-3,0,-6,3);line(c,0,3,5,3);break;
        case "monitor": rect(c,-10,-8,10,5,2);line(c,0,5,0,9);line(c,-4,9,4,9);break;
        case "folder":
            path.moveTo(-9,-7);path.lineTo(-3,-7);path.lineTo(0,-4);path.lineTo(9,-4);
            path.lineTo(9,7);path.lineTo(-9,7);path.close();c.drawPath(path,pen);break;
        case "all":
            path.moveTo(-10,-4);path.lineTo(0,-9);path.lineTo(10,-4);path.lineTo(0,1);
            path.close();c.drawPath(path,pen);
            for(int i=0;i<2;i++){line(c,-10,0,0,5);line(c,0,5,10,0);c.translate(0,4);}break;
        case "scan":
            for(int i=0;i<4;i++){line(c,-9,-4,-9,-9);line(c,-9,-9,-4,-9);c.rotate(90);}
            line(c,-6,0,6,0);break;
        case "more":
            for(int i=-1;i<=1;i++)c.drawCircle(6*i,0,.85f,pen);break;
        case "sun":
            c.drawCircle(0,0,4,pen);
            for(int i=0;i<8;i++){line(c,0,7,0,9);c.rotate(45);}break;
        case "moon":
            path.moveTo(-1,-9);path.cubicTo(-14,-6,-9,13,4,8);
            path.quadTo(8,6,9,2);path.cubicTo(0,5,-5,-4,-1,-9);c.drawPath(path,pen);break;
        }
    }
}
