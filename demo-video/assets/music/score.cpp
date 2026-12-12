// Confluence | Crossroads original score. No samples or external libraries.
// clang++ -std=c++17 -O2 score.cpp -o /tmp/confluence && /tmp/confluence
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <vector>
using namespace std;

constexpr int rate=48000, N=115*rate;
constexpr double beat=0.625, bar=beat*4, tau=6.283185307179586;
struct Frame { float l=0, r=0; };
static vector<Frame> mix(N), room(N), echoBus(N);
static uint32_t seed=20261211;
double noise(){
    seed=seed*1664525u+1013904223u;
    return seed/2147483648.0-1;
}
double hz(double p){return 440*exp2((p-69)/12);}
double osc(double phase){return sin(tau*phase);}
double ramp(double t){t=clamp(t,0.,1.);return t*t*(3.-2.*t);}
template<typename Voice>
void add(double start,double dur,double amp,double pan,double wet,double echo,Voice voice){
    int i0=round(start*rate),n=min((int)round(dur*rate),N-i0);
    double l=amp*sqrt(1-pan),r=amp*sqrt(1+pan);
    for(int i=0;i<n;++i){
        double x=voice(double(i)/rate)*ramp((n-i)/740.);
        int j=i+i0;
        if(j<0)continue;
        mix[j].l+=x*l; mix[j].r+=x*r;
        room[j].l+=wet*x*l; room[j].r+=wet*x*r;
        echoBus[j].l+=echo*x*l; echoBus[j].r+=echo*x*r;
    }
}
// Short struck glass and felted electric keys share a low-level tine transient.
void key(double start,int midi,double amp,double pan,double length,double echo=0.){
    double f=hz(midi),dec=length*(midi>=75?.74:1.);
    add(start,dec*4.3,amp,pan,.52,echo,[=](double t){
        double p=t*f, e=exp(-t/dec), tick=exp(-t*27);
        return (osc(p+.052*e*osc(p*2.001))+.29*osc(p*1.998)*e+
            .12*osc(p*3.003)*e*e+.12*tick*osc(p*5.16)+.085*osc(p*1.005+.09))
            *e*ramp(t/.006);
    });
}
void cloud(double start,double hold,int midi,double amp,double pan){
    double f=hz(midi),phase=noise();
    for(int side : {-1,1}){
        add(start,hold+1.3,amp,.42*pan+.45*side,.35,0,[=](double t){
            double p=t*f*(1.+.002*side)+phase+.024*osc(.38*t+phase*side);
            double env=ramp(t/.62)*(1-ramp((t-hold+.18)/1.45));
            return env*(osc(p)+.21*osc(2*p+.19)+.08*osc(3*p))*(.91+.09*osc(.52*t+phase));
        });
    }
}
void sub(double start,double dur,int midi,double amp){
    double f=hz(midi);
    add(start,dur,amp,0,.02,0,[=](double t){
        double p=t*f+.08*(1-exp(-t*30));
        return ramp(t/.052)*ramp((dur-t)/.115)*(.66+.34*exp(-t*3))
            *(osc(p)+.28*osc(2*p)+.14*osc(3*p)*exp(-t*6));
    });
}
void kick(double start,double amp){
    add(start,.44,amp,0,.015,0,[](double t){
        double p=49*t+2.48*(1-exp(-t*42))+.44*(1-exp(-t*260));
        return ramp(t/.002)*(osc(p)+.09*osc(2*p))*exp(-t*11);
    });
}
void snap(double start,double amp){
    double a=0,b=0;
    add(start,.24,amp,-.08,.35,0,[&](double t){
        a+=.43*(noise()-a);b+=.17*(a-b);
        double e=exp(-t*23)+(t>.013?.64*exp((.013-t)*33):0)+(t>.026?.74*exp((.026-t)*24):0);
        return ramp(t/.001)*(e*(a-b)+.26*exp(-t*43)*osc(203*t+.024*osc(413*t)));
    });
}
void hat(double start,double amp,double pan,double dec){
    double prev=0,a=0;
    add(start,dec*6,amp,pan,.19,0,[&](double t){
        double x=noise();a+=.71*(x-prev-a);prev=x;
        return ramp(t/.003)*a*exp(-t/dec);
    });
}
void swell(double cue,double amp){
    double a=0,b=0;
    add(cue-1.25,2.48,amp,.14,.66,0,[&](double t){
        double e=t<1.25?ramp(t/1.25):exp(-(t-1.25)*4);
        a+=(.035+.23*e)*(noise()-a); b+=.046*(a-b);
        return e*(a-b);
    });
}
struct Chord{int bass; int notes[5];};
constexpr Chord D{38,{54,57,61,64,66}}, B{35,{54,57,61,62,66}},
    G{31,{55,59,62,66,69}}, A{33,{52,57,59,62,64}}, F{30,{52,57,61,64,69}},
    E{40,{55,59,62,66,67}}, X{33,{52,57,61,64,71}}, H{35,{54,59,62,66,69}};
constexpr Chord harmony[]={
    D,G,A, D,F,B,G,X,
    H,D,G,A,E,F,G,X,
    E,H,G,A, D,F,H,G, E,F,G,A, H,F,G,E,A,X,
    G,D,H,A,E,F, G,B,A,X,
    D,D
};
static_assert(size(harmony)==46);
void compose(){
    for(int k=0;k<46;k++){
        auto c=harmony[k];double s=k*bar;
        bool rest=k==2||k==7||k==15||k==19||k==27||k==33||k==39||k==43;
        bool sparse=k<3||(k>=16&&k<20)||k>=44;
        bool drive=(k>=8&&k<16)||(k>=20&&k<34)||(k>=36&&k<44);
        if(k==45)break;
        double span=k==44?4.1:bar;
        for(int i=0;i<5;i++){
            cloud(s,span,c.notes[i],(sparse?.036:.027)*(1-.098*i),i*.49-.98);
            if(i<4)key(s+.011*i,c.notes[i],.053-.006*i,-.52+.28*i,sparse?.94:.58);
        }
        sub(s,rest?1.72:drive?1.46:span-.11,c.bass,sparse?.14:.185);
        if(drive){
            sub(s+1.5625,rest?.37:.88,c.bass,.145);
            if(!rest) sub(s+1.25,.28,c.bass+12,.078);
        }
        if(!sparse){
            kick(s,.27);
            if(!rest)kick(s+beat*2.5,.224);
            if(drive&&k%2==0)kick(s+beat*1.5,.14);
            for(int i=0;i<(rest?3:4);i++){
                hat(s+beat*(i+.5)+.004*noise(),.047+.008*noise(),i%2?.43:-.29,i==3?.071:.038);
                if(drive){
                    hat(s+beat*i,.021,-.34,.022);
                    if(i%2)hat(s+beat*(i+.75)+.014,.026,.42,.024);
                    if(i%2)snap(s+beat*i+.008,.142);
                }
            }
        }
        if(k>=6&&k<=43&&!(k>=16&&k<=18)){
            constexpr int arp[3][8]={{0,-1,2,1,-1,3,-1,2},{-1,0,2,-1,1,-1,4,3},{1,-1,-1,2,3,0,-1,2}};
            for(int j=0;j<(rest?5:8);j++){
                int n=arp[(k/4)%3][j];if(n<0)continue;
                key(s+beat*j/2+(j%2?.008:0),c.notes[n]+(j==6?12:0),.054+noise()*.011,
                    .46*osc(j*.3+k*.2),.156,.22);
            }
        }
    }
    // Main cell A – E – F# – C#. Sparse replies leave room for reading.
    auto phrase=[](double start,initializer_list<double> pos,initializer_list<int> pitches,double level){
        int i=0;
        for(auto n:pitches){
            key(start+pos.begin()[i]*beat,n,level*(i%2?.76:1),.17*osc(.23*i+.5),i%2?.43:.68,.31);
            i++;
        }
    };
    phrase(.12,{0,1.5,2,3.5,5,6.5,8,10},{69,76,78,73,71,74,69,71},.116);
    phrase(8,{0,1.5,2,3.5,5,6.5,8,10,11.5,13,15,16.5},{69,76,78,73,69,64,66,69,73,71,74,73},.13);
    phrase(20,{0,1.5,2,5,6.5,8,10.5,12},{66,73,74,69,76,71,69,64},.114);
    phrase(30,{0,2,3.5,5,6.5,8,11,12,13.5},{67,71,74,73,69,71,76,74,73},.108);
    phrase(40,{0,1.5,2,4,6.5,8,10,13.5},{71,78,79,74,69,71,67,64},.133);
    phrase(50,{0,1.5,2,3.5,5,6,8,10.5,12,14},{69,76,78,73,69,76,74,73,71,69},.122);
    phrase(60,{0,1.5,3,4,6,8,9.5,10,12,14},{67,71,74,73,69,71,78,79,76,71},.117);
    phrase(70,{0,1.5,2,4,5.5,6,8,9.5,10,12,15,16,18,20,21.5},{74,78,81,76,73,69,71,74,79,78,74,71,69,64,73},.117);
    phrase(85,{0,2,3.5,4,6,8,10,12},{71,74,69,66,64,62,66,69},.12);
    phrase(95,{0,1.5,2,4,6.5,8,10,11.5,13,14.5,16,18,20},{67,71,74,73,69,71,74,78,76,74,71,69,73},.11);
    phrase(110,{0,1.5,2,3.5},{69,76,78,74},.153);
    for(double at:{8.,20.,40.,50.,70.,85.,100.,110.})swell(at,.057);
}
// Dotted eighth note ping-pong followed by a damped eight-line feedback network.
void space(){
    constexpr int delay=int(.75*beat*rate);
    constexpr int lengths[]={1607,1867,2153,2467,2789,3049,3467,3761};
    double lines[8][3800]={},filtered[8]={};
    for(int i=0;i<N;i++){
        if(i>=delay){
            Frame e=echoBus[i-delay];
            mix[i].l+=e.r;mix[i].r+=e.l;
            echoBus[i].l+=e.r*.32;echoBus[i].r+=e.l*.32;
            room[i].l+=e.r*.5;room[i].r+=e.l*.5;
        }
        double sum=0,l=0,r=0;
        for(int k=0;k<8;k++){
            double x=lines[k][i%lengths[k]];
            double y=filtered[k]+.46*(x-filtered[k]);
            filtered[k]=y;
            sum+=y;
            l+=k&1?y:-y; r+=k&2?y:-y;
        }
        for(int k=0;k<8;k++){
            double inject=(k&2?room[i].r:room[i].l)*(k&4?1:-1);
            lines[k][i%lengths[k]]=inject+.79*(sum*.25-filtered[k]);
        }
        mix[i].l+=.137*l;mix[i].r+=.137*r;
    }
}
void writeWave(double gain){
    auto file=fopen("score.wav","wb");
    if(!file){perror("score.wav");exit(1);}
    auto tag=[&](const char* t){fwrite(t,1,4,file);};
    auto u32=[&](uint32_t n){fwrite(&n,4,1,file);};
    tag("RIFF");u32(36+N*4);tag("WAVE");tag("fmt ");u32(16);
    u32(1+2*65536);u32(rate);u32(rate*4);u32(4+16*65536);tag("data");u32(N*4);
    double peak=0,sum=0,block=0,hp[2]={},link=0;
    vector<int16_t> out(2*N);
    for(int i=0;i<N;i++){
        double fade=ramp(i/(.16*rate))*ramp((N-1-i)/(2.12*rate));
        int ch=0;double lr[2];
        for(double x:{mix[i].l,mix[i].r}){
            hp[ch]+=.00245*(x-hp[ch]);
            double y=.85*tanh(gain*(x-hp[ch])/.85)*fade;
            peak=max(peak,abs(y));
            sum+=y*y;block+=y*y;
            lr[ch]=y;
            out[2*i+ch]=lround(y*32767+.5*(noise()+noise())*fade);
            ch++;
        }
        link+=lr[0]*lr[1];
        if((i+1)%(rate*5)==0){
            printf("%3d s   %.1f dB RMS\n",(i+1)/rate,10*log10(block/(rate*10)));
            block=0;
        }
    }
    fwrite(out.data(),2,out.size(),file);
    fclose(file);
    printf("Peak %.2f dBFS, RMS %.2f dBFS, stereo correlation %.3f\n",20*log10(peak),10*log10(sum/(2*N)),2*link/sum);
}
int main(int argc,char** argv){
    compose();space();writeWave(argc>1?atof(argv[1]):.88);
}
