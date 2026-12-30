package local.lightlink;

import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.security.KeyStore;
import java.security.Key;
import java.nio.charset.StandardCharsets;
import java.io.IOException;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.spec.GCMParameterSpec;

final class PairVault {
    private static final String ALIAS="lightlink.device.v1";
    private static synchronized Key key()throws Exception{
        KeyStore store=KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        Key existing=store.getKey(ALIAS,null);
        if(existing!=null)return existing;
        KeyGenerator gen=KeyGenerator.getInstance("AES","AndroidKeyStore");
        gen.init(new KeyGenParameterSpec.Builder(ALIAS,
                KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
                .setKeySize(256).setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
        return gen.generateKey();
    }
    static String load(SharedPreferences prefs)throws Exception{
        String value=prefs.getString("sealed","");
        if(value.isEmpty())return prefs.getString("link","");
        String[] parts=value.split("\\.");
        Cipher aes=Cipher.getInstance("AES/GCM/NoPadding");
        aes.init(Cipher.DECRYPT_MODE,key(),new GCMParameterSpec(128,Base64.decode(parts[0],Base64.NO_WRAP)));
        return new String(aes.doFinal(Base64.decode(parts[1],Base64.NO_WRAP)),StandardCharsets.UTF_8);
    }
    static void save(SharedPreferences prefs,String value,String pair)throws Exception{
        Cipher aes=Cipher.getInstance("AES/GCM/NoPadding");
        aes.init(Cipher.ENCRYPT_MODE,key());
        String sealed=Base64.encodeToString(aes.getIV(),Base64.NO_WRAP)+"."
                +Base64.encodeToString(aes.doFinal(value.getBytes(StandardCharsets.UTF_8)),Base64.NO_WRAP);
        SharedPreferences.Editor edit=prefs.edit().remove("link").putString("sealed",sealed);
        if(pair!=null)edit.putString("pair",pair).remove("project");
        if(!edit.commit())throw new IOException("设备配对未保存");
    }
}
