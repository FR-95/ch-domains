#include <fstream>
#include <iostream>
#include <string>
#include <string_view>
#include <iterator>
int main(int argc,char**argv){
 if(argc!=3)return 2;
 std::ifstream af(argv[1],std::ios::binary),bf(argv[2],std::ios::binary);
 if(!af||!bf)return 3;
 std::string a((std::istreambuf_iterator<char>(af)),{}),b((std::istreambuf_iterator<char>(bf)),{});
 size_t i=0,j=0;
 auto next=[](const std::string&s,size_t at){auto n=s.find('\n',at);return n==std::string::npos?s.size():n;};
 while(i<a.size()||j<b.size()){
  size_t ae=next(a,i),be=next(b,j);
  std::string_view av(a.data()+i,ae-i),bv(b.data()+j,be-j);
  int c=i==a.size()?1:j==b.size()?-1:av.compare(bv);
  if(c<0){std::cout<<'-'<<av<<'\n';i=ae==a.size()?ae:ae+1;}
  else if(c>0){std::cout<<'+'<<bv<<'\n';j=be==b.size()?be:be+1;}
  else{i=ae==a.size()?ae:ae+1;j=be==b.size()?be:be+1;}
 }
 return 0;
}
