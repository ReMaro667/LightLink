package local.lightlink;

import android.app.Activity;
import android.app.Dialog;
import android.content.Intent;
import android.database.Cursor;
import android.graphics.*;
import android.media.ExifInterface;
import android.net.Uri;
import android.os.Bundle;
import android.provider.OpenableColumns;
import android.view.*;
import android.widget.*;
import java.io.*;
import java.util.*;
import java.util.concurrent.*;
import org.json.*;

/** Android's document picker grants access only to the user's selection. */
final class Attachments {
    private static final int PHOTO=71, FILE=72, SAVE=73;
    final Main a;
    final ExecutorService io=Executors.newSingleThreadExecutor();
    boolean supported,reading;
    String pickerKey="";
    JSONObject saving;
    LinearLayout tray;
    HorizontalScrollView strip;

    Attachments(Main activity){a=activity;}
    void save(Bundle b){
        b.putString("picker",pickerKey);
        if(saving!=null)b.putString("saving",saving.toString());
    }
    void restore(Bundle b){
        pickerKey=b.getString("picker","");
        try{if(b.containsKey("saving"))saving=new JSONObject(b.getString("saving"));}
        catch(JSONException ignored){}
    }
    boolean current(String key){
        return a.link!=null&&a.screen.equals("chat")&&a.draftKey().equals(key);
    }
    void menu(){
        if(a.sending||reading){a.pop("正在处理附件，请稍候");return;}
        a.hideInput();
        LinearLayout box=a.sheet("附件与项目");
        JSONObject project=a.projects.get(a.project);
        if(supported&&project!=null&&a.online()){
            boolean write=a.canUpload(),download=project.optBoolean("downloads"),follow=a.followsCodex();
            box.addView(a.button("发送图片",true,v->pick(PHOTO)));
            a.gap(box,8);
            box.addView(a.button(write?"上传文件":follow?"上传文件  ·  未开启":"上传文件  ·  需开启读写",false,v->{
                if(write)pick(FILE);else a.pop(follow?"请在电脑端点项目旁的 •••，开启项目文件上传":"请在电脑端点项目旁的 •••，开启读写与手机审批");
            }));
            a.gap(box,8);
            box.addView(a.button(download?"浏览和下载项目文件":"项目文件下载  ·  未开启",false,v->{
                if(download)browse("",0);else a.pop("请在电脑端点项目旁的 •••，开启项目文件下载");
            }));
            a.gap(box,12);
            box.addView(a.label("最多 4 个附件，共 16 MB。单张图片最多 8 MB。点发送后，图片交给模型，普通文件保存在项目新目录中。",13,a.GRAY,false));
        }else box.addView(a.label(a.online()?"请更新电脑端至 0.17 以使用附件":"请先连接电脑",14,a.GRAY,false));
        a.gap(box,12);
        box.addView(a.button("选择项目新建对话",false,v->{a.closeSheet();a.sidebar.show(Sidebar.Fold.CREATE);}));
    }
    void pick(int code){
        if(a.drafts.pending(a.draftKey())!=null){a.pop("请先核对上一条消息的发送结果");return;}
        if(a.drafts.files(a.draftKey()).size()>=4){a.pop("每条消息最多 4 个附件");return;}
        Intent intent=new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType(code==PHOTO?"image/*":"*/*").putExtra(Intent.EXTRA_ALLOW_MULTIPLE,true);
        if(code==PHOTO)intent.putExtra(Intent.EXTRA_MIME_TYPES,new String[]{"image/jpeg","image/png","image/webp","image/gif"});
        launch(intent,code);
    }
    void launch(Intent intent,int code){
        pickerKey=a.draftKey();
        a.closeSheet();
        try{a.startActivityForResult(intent,code);}
        catch(RuntimeException e){pickerKey="";saving=null;a.pop("无法打开系统文件选择器");}
    }
    void result(int code,int result,Intent data){
        if(code!=PHOTO&&code!=FILE&&code!=SAVE)return;
        String key=pickerKey;pickerKey="";
        JSONObject target=saving;saving=null;
        if(result!=Activity.RESULT_OK||data==null)return;
        if(!current(key)){
            // The system can recreate the activity while the document picker is open.
            // Wait for the restored pairing and chat before using a returned URI.
            if(a.link!=null&&a.screen.equals("list")&&!a.resumeProject.isEmpty()
                    &&key.equals(a.computers.active().draftKey(a.resumeProject,a.resumeThread))){
                pickerKey=key;saving=target;
                restored=()->result(code,result,data);
            }else a.pop("会话已变化，请重新选择");
            return;
        }
        if(code==SAVE){
            Uri dest=data.getData();
            if(target!=null&&dest!=null&&"content".equals(dest.getScheme()))fetch(target,dest);
            return;
        }
        ArrayList<Uri> uris=new ArrayList<>();
        if(data.getClipData()!=null){
            for(int i=0;i<data.getClipData().getItemCount()&&i<5;i++)uris.add(data.getClipData().getItemAt(i).getUri());
        }else uris.add(data.getData());
        List<JSONObject> previous=a.drafts.files(key);
        if(previous.size()+uris.size()>4){a.pop("每条消息最多 4 个附件");return;}
        long used=0;
        for(JSONObject f:previous)used+=Math.max(0,f.optLong("size"));
        final long left=16L*Link.MB-used;
        reading=true;a.paintStatus();
        io.execute(()->{
            ArrayList<JSONObject> added=new ArrayList<>();
            String problem="无法读取所选文件，请重新选择";
            try{
                long remaining=left;
                for(Uri uri:uris){
                    if(uri==null||!"content".equals(uri.getScheme()))throw new IOException();
                    String name=code==PHOTO?"图片.jpg":"附件";
                    long size=-1;
                    String[] columns={OpenableColumns.DISPLAY_NAME,OpenableColumns.SIZE};
                    try(Cursor c=a.getContentResolver().query(uri,columns,null,null,null)){
                        if(c!=null&&c.moveToFirst()){
                            int n=c.getColumnIndex(columns[0]),s=c.getColumnIndex(columns[1]);
                            if(n>=0&&!c.isNull(n))name=c.getString(n);
                            if(s>=0&&!c.isNull(s))size=c.getLong(s);
                        }
                    }
                    if(size>remaining||code==PHOTO&&size>8L*Link.MB){
                        problem="图片单张最多 8 MB，附件合计最多 16 MB";throw new IOException();
                    }
                    if(name.length()>120||uri.toString().length()>4096){
                        problem="文件名或地址过长，请更名后重试";throw new IOException();
                    }
                    remaining-=Math.max(0,size);
                    added.add(new JSONObject().put("name",name).put("uri",uri.toString()).put("size",size).put("photo",code==PHOTO));
                }
                problem="";
            }catch(Exception ignored){}
            String error=problem;
            a.ui.post(()->{
                reading=false;
                if(current(key)){
                    if(error.isEmpty())for(JSONObject file:added)a.drafts.attach(key,file);
                    else a.pop(error);
                    paint();
                }
                if(a.link!=null)a.paintStatus();
            });
        });
    }
    Runnable restored;
    void create(LinearLayout parent){
        strip=new HorizontalScrollView(a);tray=a.row(true);strip.addView(tray);
        parent.addView(strip,-1,-2);paint();
        if(restored!=null){a.ui.post(restored);restored=null;}
    }
    void paint(){
        tray.removeAllViews();
        String key=a.draftKey();
        List<JSONObject> files=a.drafts.files(key);
        strip.setVisibility(files.isEmpty()?View.GONE:View.VISIBLE);
        for(JSONObject file:files){
            LinearLayout chip=a.row(true);a.box(chip,a.SUB,14);
            chip.setPadding(a.dp(6),a.dp(4),0,a.dp(4));
            if(file.optBoolean("photo")){
                ImageView image=new ImageView(a);image.setScaleType(ImageView.ScaleType.CENTER_CROP);
                chip.addView(image,a.dp(40),a.dp(40));
                local(file,image);
                chip.setOnClickListener(v->local(file,null));
            }
            TextView title=a.single(file.optString("name"),13,a.INK,true);
            title.setMaxWidth(a.dp(130));title.setPadding(a.dp(7),0,0,0);chip.addView(title);
            TextView remove=a.label("×",22,a.GRAY,false);remove.setGravity(Gravity.CENTER);
            remove.setContentDescription("移除 "+file.optString("name"));
            remove.setOnClickListener(v->{
                if(!current(key)||a.sending||a.awaitingReceipt)return;
                a.drafts.remove(key,file);paint();
            });
            chip.addView(remove,a.dp(43),a.dp(44));
            LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-2,-2);
            lp.setMargins(0,0,a.dp(6),a.dp(6));tray.addView(chip,lp);
        }
    }
    InputStream open(JSONObject file)throws IOException{
        InputStream in=a.getContentResolver().openInputStream(Uri.parse(file.optString("uri")));
        if(in==null)throw new IOException();
        return in;
    }
    void local(JSONObject file,ImageView thumbnail){
        int g=a.generation;
        io.execute(()->{
            try{
                BitmapFactory.Options opts=new BitmapFactory.Options();opts.inJustDecodeBounds=true;
                try(InputStream in=open(file)){BitmapFactory.decodeStream(in,null,opts);}
                sample(opts,thumbnail==null?1800:180);
                Bitmap bitmap;
                try(InputStream in=open(file)){bitmap=BitmapFactory.decodeStream(in,null,opts);}
                try(InputStream in=open(file)){bitmap=orient(bitmap,in);}
                Bitmap ready=bitmap;
                a.ui.post(()->{
                    if(g!=a.generation)return;
                    if(thumbnail!=null)thumbnail.setImageBitmap(ready);
                    else show(ready,file);
                });
            }catch(Exception e){if(thumbnail==null)a.ui.post(()->a.pop("无法预览图片，请重新选择"));}
        });
    }
    static void sample(BitmapFactory.Options opts,int max)throws IOException{
        int edge=Math.max(opts.outWidth,opts.outHeight);
        if(opts.outWidth<=0||opts.outHeight<=0||edge>65535)throw new IOException();
        opts.inSampleSize=1;
        while(edge/opts.inSampleSize>max)opts.inSampleSize*=2;
        opts.inJustDecodeBounds=false;
    }
    static Bitmap orient(Bitmap src,InputStream in)throws IOException{
        if(src==null)throw new IOException();
        int orientation;
        try{orientation=new ExifInterface(in).getAttributeInt(ExifInterface.TAG_ORIENTATION,1);}
        catch(IOException ex){return src;}
        Matrix m=new Matrix();
        switch(orientation){
            case 2:m.setScale(-1,1);break;
            case 3:m.setRotate(180);break;
            case 4:m.setScale(1,-1);break;
            case 5:m.setRotate(90);m.postScale(-1,1);break;
            case 6:m.setRotate(90);break;
            case 7:m.setRotate(270);m.postScale(-1,1);break;
            case 8:m.setRotate(270);break;
            default:return src;
        }
        return Bitmap.createBitmap(src,0,0,src.getWidth(),src.getHeight(),m,true);
    }
    void show(Bitmap bitmap,JSONObject file){
        LinearLayout box=a.sheet("图片预览");
        ImageView image=new ImageView(a);image.setImageBitmap(bitmap);
        image.setAdjustViewBounds(true);image.setScaleType(ImageView.ScaleType.FIT_CENTER);
        image.setMaxHeight((int)(a.getResources().getDisplayMetrics().heightPixels*.6f));
        image.setContentDescription(file.optString("name"));box.addView(image,-1,-2);
        a.gap(box,10);box.addView(a.label(file.optString("name"),13,a.GRAY,false));
        if(!file.has("uri")){
            a.gap(box,10);box.addView(a.button("保存到手机",true,v->saveAs(file)));
        }
    }
    JSONArray upload(Link server,String project,int gen,List<JSONObject> files)throws Exception{
        JSONArray ids=new JSONArray();
        int[] used={0};
        for(JSONObject file:files){
            int before=used[0];
            try(InputStream in=open(file)){
                String id=server.upload(project,file.getString("name"),file.getBoolean("photo"),in,
                        16*Link.MB-before,n->{
                    if(gen!=a.generation||server!=a.link)throw new CancellationException();
                    used[0]=before+n;
                    String msg="正在上传 "+(ids.length()+1)+"/"+files.size()+"  ·  "+size(used[0]);
                    a.ui.post(()->{if(gen==a.generation&&a.sending)a.info.setText(msg);});
                });
                ids.put(id);
            }
        }
        return ids;
    }
    String size(long bytes){
        return bytes<Link.MB?((bytes+1023)/1024)+" KB":String.format(Locale.ROOT,"%.1f MB",bytes/(double)Link.MB);
    }
    void browse(String path,int offset){
        LinearLayout box=a.sheet("项目文件");
        Dialog panel=a.sheet;
        if(!path.isEmpty()){
            String parent=path.substring(0,Math.max(0,path.lastIndexOf('/')));
            box.addView(a.button("↑  "+path,false,v->browse(parent,0)));
        }
        TextView note=a.label("正在读取…",14,a.GRAY,false);box.addView(note);
        Link server=a.link;String key=a.project;int g=a.generation;
        io.execute(()->{
            try{
                JSONObject data=server.post("files",new JSONObject().put("projectId",key).put("path",path).put("offset",offset));
                JSONArray files=data.getJSONArray("files");
                for(int i=0;i<files.length();i++){
                    JSONObject file=files.getJSONObject(i);
                    file.put("path",(path.isEmpty()?"":path+"/")+file.getString("name"));
                }
                a.ui.post(()->{
                    if(panel!=a.sheet||g!=a.generation)return;
                    note.setText(files.length()==0?"此处没有可下载的文件":"点文件名下载，点图片预览");
                    if(offset>0)box.addView(a.button("上一页",false,v->browse(path,offset-100)));
                    for(int i=0;i<files.length();i++)card(box,files.optJSONObject(i));
                    if(data.optBoolean("more"))box.addView(a.button("下一页",false,v->browse(path,offset+100)));
                });
            }catch(Exception e){a.ui.post(()->{if(panel==a.sheet)note.setText(a.error(e));});}
        });
    }
    void card(LinearLayout box,JSONObject file){
        String name=file.optString("name");
        boolean folder=file.optBoolean("folder"),picture=file.has("image")||name.toLowerCase(Locale.ROOT).matches(".*\\.(png|webp|jpe?g|gif|bmp|heic)");
        LinearLayout row=a.row(true);a.box(row,a.SUB,12);
        row.setPadding(a.dp(12),a.dp(4),a.dp(6),a.dp(4));row.setMinimumHeight(a.dp(54));
        LinearLayout desc=a.row(false);desc.addView(a.single(name,14,a.INK,true));
        String detail=folder?"文件夹":file.has("size")?size(file.optLong("size")):file.optString("path","对话图片");
        desc.addView(a.single(detail,12,a.GRAY,false));row.addView(desc,a.flex());
        row.setOnClickListener(v->{if(folder)browse(file.optString("path"),0);else if(picture)fetch(file,null);else saveAs(file);});
        if(picture&&!folder){
            TextView view=a.label("预览",13,a.ACCENT,true);
            view.setGravity(Gravity.CENTER);view.setOnClickListener(v->fetch(file,null));
            row.addView(view,a.dp(46),a.dp(44));
        }
        TextView button=a.label(folder?"打开":"下载",14,a.ACCENT,true);button.setGravity(Gravity.CENTER);
        if(!folder)button.setOnClickListener(v->saveAs(file));
        row.addView(button,a.dp(52),a.dp(44));
        a.gap(box,6);box.addView(row,-1,-2);
    }
    void saveAs(JSONObject file){
        if(file.optLong("size")>128L*Link.MB){a.pop("下载文件最大 128 MB");return;}
        saving=file;
        String name=file.optString("name");
        String extension=name.substring(name.lastIndexOf('.')+1).toLowerCase(Locale.ROOT);
        String mime=android.webkit.MimeTypeMap.getSingleton().getMimeTypeFromExtension(extension);
        launch(new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType(mime==null?"application/octet-stream":mime).putExtra(Intent.EXTRA_TITLE,name),SAVE);
    }
    void fetch(JSONObject file,Uri dest){
        boolean preview=dest==null;
        LinearLayout box=a.sheet(preview?"正在加载图片":"正在下载");
        Dialog panel=a.sheet;
        TextView status=a.label(file.optString("name"),14,a.GRAY,false);box.addView(status);
        Link server=a.link;String key=a.project,id=a.tid;int g=a.generation;
        java.util.concurrent.atomic.AtomicBoolean cancelled=new java.util.concurrent.atomic.AtomicBoolean();
        panel.setOnDismissListener(d->{cancelled.set(true);if(a.sheet==panel)a.sheet=null;});
        io.execute(()->{
            File tmp=null;
            try{
                tmp=File.createTempFile("ll-",".part",a.getCacheDir());
                try(OutputStream out=new FileOutputStream(tmp)){
                    JSONObject ref=new JSONObject(file.toString()).put("id",id);
                    server.download(key,ref,out,preview?16*Link.MB:128*Link.MB,n->{
                        if(g!=a.generation||cancelled.get())throw new CancellationException();
                        a.ui.post(()->status.setText(file.optString("name")+"  ·  "+size(n)));
                    });
                }
                if(g!=a.generation||cancelled.get())return;
                if(preview){
                    BitmapFactory.Options opts=new BitmapFactory.Options();opts.inJustDecodeBounds=true;
                    BitmapFactory.decodeFile(tmp.getPath(),opts);sample(opts,1800);
                    Bitmap raw=BitmapFactory.decodeFile(tmp.getPath(),opts);
                    try(InputStream in=new FileInputStream(tmp)){
                        Bitmap bitmap=orient(raw,in);
                        a.ui.post(()->{if(g==a.generation&&panel==a.sheet)show(bitmap,file);});
                    }
                }else{
                    try(InputStream in=new FileInputStream(tmp);OutputStream out=a.getContentResolver().openOutputStream(dest,"wt")){
                        if(out==null)throw new IOException();
                        byte[] buf=new byte[65536];
                        for(int n;(n=in.read(buf))!=-1;)out.write(buf,0,n);
                    }
                    a.ui.post(()->{if(panel==a.sheet){a.closeSheet();a.pop("已保存到手机");}});
                }
            }catch(Exception e){
                a.ui.post(()->{if(panel==a.sheet){
                    status.setText(e instanceof Link.Rejected?e.getMessage():preview?"预览失败，请下载查看（预览上限 16 MB）":"下载失败，请检查网络和存储空间");
                    if(preview)box.addView(a.button("下载原文件",false,v->saveAs(file)));
                }});
            }finally{if(tmp!=null)tmp.delete();}
        });
    }
}
